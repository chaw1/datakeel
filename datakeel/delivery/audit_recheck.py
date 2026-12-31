# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Read an earlier audit receipt and state what became of each content-keyed leakage finding.

Comparison uses finding keys only. Sample names, paths and line numbers are shown to readers
but never decide a status.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import ConfigDict, Field, JsonValue, model_validator
from pydantic import ValidationError as ModelValidationError

from datakeel.core.errors import ValidationError
from datakeel.core.models import BoundaryModel
from datakeel.core.training_models import SplitName
from datakeel.delivery.audit_findings import GROUP_RULE, ContentIndex, location_splits
from datakeel.delivery.audit_models import (
    AbsenceReason,
    AuditChecks,
    AuditFinding,
    AuditInventory,
    FindingLocation,
    RecheckItem,
    RecheckReason,
    RecheckReport,
    RecheckSummary,
)

ABSENT_NOTE = "Content is no longer in this batch; it may have been removed or rewritten."
_ERROR_FIELDS = 5
_PAIR_SIZE = 2
_Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
_NOT_COMPARABLE_STEP = (
    "Nothing was compared and this is not a pass. Run audit --json on both batches with the "
    "same Datakeel version and checks, every sample in train, val or test, then compare again."
)
_COVERAGE = {
    "insufficient_splits": "fewer than two splits",
    "incomplete_splits": "some samples have no split",
}


class _Lenient(BoundaryModel):
    # Deliberate exception to forbidding unknown fields: a baseline may come from a newer
    # release that added fields, as with COCO documents. Required fields are still validated.
    model_config = ConfigDict(extra="ignore", frozen=True)


class BaselineLocation(_Lenient):
    """Read one recorded sample location."""

    id: str
    split: SplitName


class BaselineFinding(_Lenient):
    """Read one recorded finding; only its key decides the comparison."""

    key: str = Field(min_length=1)
    rule: str
    content: tuple[_Digest, ...] = Field(min_length=1)
    splits: tuple[SplitName, ...] = ()
    locations: tuple[BaselineLocation, ...] = ()

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        """Reject a damaged key before it can make a new finding appear pre-existing."""
        if self.key != ":".join((self.rule, *self.content)):
            message = "Finding key disagrees with its rule or fingerprints"
            raise ValueError(message)
        if self.rule in {"leakage.exact", GROUP_RULE} and len(self.content) != 1:
            message = "An exact or group finding requires one fingerprint"
            raise ValueError(message)
        if self.rule in {"leakage.image", "leakage.text"} and (
            len(self.content) != _PAIR_SIZE or self.content[0] >= self.content[1]
        ):
            message = "A near-duplicate finding requires two distinct ordered fingerprints"
            raise ValueError(message)
        return self


class BaselineChecks(_Lenient):
    """Read the checked scope recorded by the baseline."""

    fingerprint_version: int
    signals: tuple[str, ...]
    image_threshold: int
    text_threshold: int
    coverage: str


class BaselineInventory(_Lenient):
    """Read the baseline batch inventory digest."""

    sample_count: int = Field(ge=0)
    digest: _Digest


class _BaselineLeakage(_Lenient):
    pairs: tuple[dict[str, JsonValue], ...]


class BaselineReceipt(_Lenient):
    """Accept any ``audit --json`` receipt; older receipts simply lack the content keys."""

    schema_version: Literal[1]
    leakage: _BaselineLeakage
    leakage_status: str
    format: str | None = None
    splits: dict[str, int] | None = None
    unassigned_count: int | None = Field(default=None, ge=0)
    findings: tuple[BaselineFinding, ...] | None = None
    inventory: BaselineInventory | None = None
    checks: BaselineChecks | None = None

    @model_validator(mode="after")
    def validate_evidence(self) -> Self:
        """Keep old receipts readable while rejecting contradictory evidence in new ones."""
        if self.checks is not None and self.checks.coverage != self.leakage_status:
            message = "Baseline coverage disagrees with its leakage status"
            raise ValueError(message)
        if self.findings is not None:
            keys = {finding.key for finding in self.findings}
            if len(keys) != len(self.findings) or bool(keys) != bool(self.leakage.pairs):
                message = "Baseline findings are duplicated or inconsistent with leakage pairs"
                raise ValueError(message)
        if self.splits is not None and self.unassigned_count is not None:
            total = sum(self.splits.values()) + self.unassigned_count
            if self.inventory is not None and self.inventory.sample_count != total:
                message = "Baseline inventory disagrees with split counts"
                raise ValueError(message)
        return self


def _problems(error: ModelValidationError) -> str:
    found: set[str] = set()
    for item in error.errors(include_input=False):
        where = ".".join(str(part) for part in item["loc"]) or "document"
        found.add(f"{where}: {item['type']}")
    return "; ".join(sorted(found)[:_ERROR_FIELDS])


def parse_baseline(text: str | bytes) -> BaselineReceipt:
    """Validate receipt JSON; errors name no receipt value."""
    try:
        return BaselineReceipt.model_validate_json(text)
    except ModelValidationError as error:
        message = f"Baseline is not a datakeel audit --json receipt ({_problems(error)})"
        raise ValidationError(message) from error


def load_baseline(path: Path) -> BaselineReceipt:
    """Read a receipt; errors name neither the file path nor any receipt value."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        message = f"Baseline receipt could not be read ({type(error).__name__})"
        raise ValidationError(message) from error
    return parse_baseline(text)


def comparability(baseline: BaselineReceipt, checks: AuditChecks) -> tuple[RecheckReason, ...]:
    """List every reason the two receipts differ in scope; an empty result means comparable."""
    before = baseline.checks
    if baseline.findings is None or before is None:
        detail = (
            "The baseline has no content fingerprints (made by a Datakeel without recheck). "
            "Run audit --json on the earlier batch with this version and use that receipt."
        )
        return (RecheckReason(code="baseline_has_no_content_keys", detail=detail),)
    reasons = [
        RecheckReason(code=code, detail=f"baseline {old}; this batch {new}")
        for code, old, new in (
            (
                "fingerprint_version_differs",
                str(before.fingerprint_version),
                str(checks.fingerprint_version),
            ),
            ("signals_differ", ",".join(sorted(before.signals)), ",".join(sorted(checks.signals))),
            ("image_threshold_differs", str(before.image_threshold), str(checks.image_threshold)),
            ("text_threshold_differs", str(before.text_threshold), str(checks.text_threshold)),
        )
        if old != new
    ]
    for code, side, coverage in (
        ("baseline_not_fully_checked", "baseline", before.coverage),
        ("current_not_fully_checked", "this batch", checks.coverage),
    ):
        if coverage != "checked":
            detail = f"{side} leakage_status is {coverage} ({_COVERAGE.get(coverage, coverage)})"
            reasons.append(RecheckReason(code=code, detail=detail))
    return tuple(reasons)


def _locations(values: Iterable[BaselineLocation]) -> tuple[FindingLocation, ...]:
    return tuple(FindingLocation(id=item.id, split=item.split) for item in values)


def _subject(rule: str) -> str:
    return "group" if rule == GROUP_RULE else "content"


def _by_content(findings: Iterable[AuditFinding | BaselineFinding]) -> dict[str, list[str]]:
    keys: dict[str, list[str]] = defaultdict(list)
    for finding in findings:
        if finding.rule != GROUP_RULE:
            for value in finding.content:
                keys[value].append(finding.key)
    return keys


def _related(
    finding: AuditFinding | BaselineFinding, other: dict[str, list[str]]
) -> tuple[str, ...]:
    if finding.rule == GROUP_RULE:
        return ()
    return tuple(sorted({key for value in finding.content for key in other.get(value, ())}))


def _still(old: BaselineFinding, new: AuditFinding) -> RecheckItem:
    before = tuple(sorted(old.splits))
    moved = f" (baseline: {', '.join(before)})" if before != new.splits else ""
    return RecheckItem(
        status="still_present",
        key=new.key,
        rule=new.rule,
        splits_before=old.splits,
        splits_now=new.splits,
        locations_before=_locations(old.locations),
        locations_now=new.locations,
        note=f"Still across {', '.join(new.splits)}{moved}.",
        next_step=f"Keep this {_subject(new.rule)} in one split before accepting the batch.",
    )


def _gone(old: BaselineFinding, index: ContentIndex, related: tuple[str, ...]) -> RecheckItem:
    now = index.locate(old.rule, old.content)
    splits = location_splits(now)
    subject = _subject(old.rule).capitalize()
    reason: AbsenceReason
    if not all(index.contains(old.rule, value) for value in old.content):
        reason, note = "content_absent", ABSENT_NOTE
        step = (
            "Not proof of a fix: compare with the related new finding, which may be a rewrite."
            if related
            else "Not proof of a fix: confirm with the sender that it was removed on purpose."
        )
    elif len(splits) == 1:
        reason = "single_split"
        note = f"{subject} is still in this batch, now only in {splits[0]}."
        step = f"Confirm that {splits[0]} is the intended split; the other split lost its copies."
        if related:
            step += " The related new finding may be a rewrite of those copies."
    else:
        reason = "not_matched"
        note = f"{subject} is still in {', '.join(splits)}, but this rule no longer matched it."
        step = "Review these copies by hand before accepting the batch."
    return RecheckItem(
        status="no_longer_present",
        key=old.key,
        rule=old.rule,
        reason=reason,
        splits_before=old.splits,
        splits_now=splits,
        locations_before=_locations(old.locations),
        locations_now=now,
        related_keys=related,
        note=note,
        next_step=step,
    )


def _new(new: AuditFinding, related: tuple[str, ...]) -> RecheckItem:
    hint = "; it shares content with a baseline finding and may be a rewrite" if related else ""
    subject = _subject(new.rule)
    return RecheckItem(
        status="new",
        key=new.key,
        rule=new.rule,
        splits_now=new.splits,
        locations_now=new.locations,
        related_keys=related,
        note=f"Not in the baseline{hint}.",
        next_step=f"Keep this {subject} in one split, or ask the sender why it appeared.",
    )


def _not_compared(key: str, old: BaselineFinding | None, new: AuditFinding | None) -> RecheckItem:
    return RecheckItem(
        status="not_comparable",
        key=key,
        rule=key.split(":", 1)[0],
        splits_before=old.splits if old is not None else (),
        splits_now=new.splits if new is not None else (),
        locations_before=_locations(old.locations) if old is not None else (),
        locations_now=new.locations if new is not None else (),
        note="Not compared; see the reasons this recheck is not comparable.",
        next_step="Resolve the not-comparable reasons, then run the recheck again.",
    )


def _compared(
    previous: dict[str, BaselineFinding], current: dict[str, AuditFinding], index: ContentIndex
) -> tuple[RecheckItem, ...]:
    old_content, new_content = _by_content(previous.values()), _by_content(current.values())
    still = (_still(previous[key], current[key]) for key in sorted(previous.keys() & current))
    gone = (
        _gone(previous[key], index, _related(previous[key], new_content))
        for key in sorted(previous.keys() - current.keys())
    )
    new = (
        _new(current[key], _related(current[key], old_content))
        for key in sorted(current.keys() - previous.keys())
    )
    return (*still, *gone, *new)


def _next_step(reasons: tuple[RecheckReason, ...], summary: RecheckSummary) -> str:
    if reasons:
        return _NOT_COMPARABLE_STEP
    if summary.still_present or summary.new:
        return (
            "Resolve still-present and new findings before accepting. To block only new ones in "
            "CI, keep the earlier receipt as the baseline and add --fail-on-new."
        )
    if summary.no_longer_present:
        return (
            "No baseline finding remains and none is new. No longer present is not proof of a "
            "fix: review each reason."
        )
    return "Neither the baseline nor this batch has leakage findings."


def _inventory_status(
    before: BaselineInventory | None, now: AuditInventory
) -> Literal["same", "different", "unknown"]:
    if before is None:
        return "unknown"
    return "same" if before.digest == now.digest else "different"


def compare_baseline(
    baseline: BaselineReceipt,
    findings: tuple[AuditFinding, ...],
    inventory: AuditInventory,
    checks: AuditChecks,
    index: ContentIndex,
) -> RecheckReport:
    """Classify findings by content key; differing checks make every finding not comparable."""
    previous = {finding.key: finding for finding in baseline.findings or ()}
    current = {finding.key: finding for finding in findings}
    reasons = comparability(baseline, checks)
    if reasons:
        items = tuple(
            _not_compared(key, previous.get(key), current.get(key))
            for key in sorted(previous.keys() | current.keys())
        )
    else:
        items = _compared(previous, current, index)
    counts = Counter(item.status for item in items)
    summary = RecheckSummary(
        still_present=counts["still_present"],
        no_longer_present=counts["no_longer_present"],
        new=counts["new"],
        not_comparable=counts["not_comparable"],
    )
    before = baseline.inventory
    return RecheckReport(
        comparable=not reasons,
        reasons=reasons,
        inventory=_inventory_status(before, inventory),
        baseline_sample_count=None if before is None else before.sample_count,
        summary=summary,
        items=items,
        next_step=_next_step(reasons, summary),
    )
