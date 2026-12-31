# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Rebuild the machine-written part of a hand-edited case.json from the two receipts beside it.

``recheck-case`` copies every machine field of a case from the two receipts it keeps: each
revision from its own receipt, statuses, reasons and counts from the ``recheck`` block of the
later one. Those two receipts are enough to rebuild that part offline, without any dataset.
Before rebuilding, the later receipt's comparison is checked against the earlier receipt's
findings, scope and inventory with the rules ``audit --baseline`` uses, so receipts from
different cases are never taken for one comparison. People's verdicts, causes, review answers
and dataset name are carried over by finding key.

This guards against mistakes, not forgery: someone who rewrites a receipt together with the
digest recorded for it is not detected. Why content disappeared is taken from the later
receipt, because only the data could say more.
"""

import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Literal

from pydantic import ConfigDict, Field
from pydantic import ValidationError as ModelValidationError

from datakeel.core.errors import ValidationError
from datakeel.core.models import BoundaryModel
from datakeel.core.training_models import SplitName
from datakeel.delivery.audit_models import (
    AbsenceReason,
    AuditChecks,
    RecheckReport,
    RecheckStatus,
)
from datakeel.delivery.audit_recheck import BaselineReceipt, comparability, parse_baseline
from datakeel.delivery.recheck_case import (
    CaseFinding,
    CaseRecord,
    build_case,
    case_revision,
    dataset_label,
)
from datakeel.delivery.recheck_summary_models import (
    CaseCheck,
    EvidenceState,
    SummaryInput,
    SummaryInvalid,
)

_RECORD = ("comparable", "reasons", "inventory", "summary", "measured")
_REVISION = (
    "receipt_sha256",
    "format",
    "sample_count",
    "splits",
    "unassigned_count",
    "leakage_status",
    "inventory_digest",
    "finding_count",
    "checks",
)
_FINDING = ("rule", "status", "reason", "splits_before", "splits_now", "related_keys")


class _Lenient(BoundaryModel):
    # Same deliberate exception as baseline receipts: a receipt from a newer release may carry
    # fields this one does not know. Required fields are still validated.
    model_config = ConfigDict(extra="ignore", frozen=True)


class _Reason(_Lenient):
    code: str
    detail: str = ""


class _Item(_Lenient):
    status: RecheckStatus
    key: str = Field(min_length=1)
    rule: str
    reason: AbsenceReason | None = None
    splits_before: tuple[SplitName, ...] = ()
    splits_now: tuple[SplitName, ...] = ()
    related_keys: tuple[str, ...] = ()


class _Counts(_Lenient):
    still_present: int = Field(default=0, ge=0)
    no_longer_present: int = Field(default=0, ge=0)
    new: int = Field(default=0, ge=0)
    not_comparable: int = Field(default=0, ge=0)


class _Comparison(_Lenient):
    comparable: bool
    reasons: tuple[_Reason, ...] = ()
    inventory: Literal["same", "different", "unknown"]
    baseline_sample_count: int | None = None
    summary: _Counts
    items: tuple[_Item, ...]


class _LaterReceipt(BaselineReceipt):
    recheck: _Comparison | None = None


class _Claimed(_Lenient):
    dataset: str | None = None


@dataclass(frozen=True, slots=True)
class _Receipts:
    before: bytes
    after: bytes
    earlier: BaselineReceipt
    later: BaselineReceipt
    comparison: _Comparison
    checks: AuditChecks


type ReceiptRead = tuple[EvidenceState, bytes | None]
type _Outcome = tuple[CaseCheck, tuple[str, ...], CaseRecord]


def receipt_evidence(data: bytes, recorded_sha256: str) -> EvidenceState:
    """Say whether receipt bytes match the digest a case recorded and read as a receipt."""
    if hashlib.sha256(data).hexdigest() != recorded_sha256:
        return "mismatch"
    try:
        parse_baseline(data)
    except ValidationError:
        return "unreadable"
    return "verified"


def _receipts(before: ReceiptRead, after: ReceiptRead) -> _Receipts | None:
    (state_before, data_before), (state_after, data_after) = before, after
    if data_before is None or data_after is None or {state_before, state_after} != {"verified"}:
        return None
    try:
        earlier = parse_baseline(data_before)
        later = _LaterReceipt.model_validate_json(data_after)
        scope = later.checks
        checks = None if scope is None else AuditChecks.model_validate(scope.model_dump())
    except (ValidationError, ModelValidationError):
        return None
    comparison = later.recheck
    if comparison is None or checks is None or later.findings is None or later.inventory is None:
        return None
    return _Receipts(data_before, data_after, earlier, later, comparison, checks)


def _expected(old: set[str], new: set[str], *, comparable: bool) -> dict[str, str]:
    if not comparable:
        return dict.fromkeys(old | new, "not_comparable")
    return {
        **dict.fromkeys(old & new, "still_present"),
        **dict.fromkeys(old - new, "no_longer_present"),
        **dict.fromkeys(new - old, "new"),
    }


def _statuses_differ(receipts: _Receipts) -> bool:
    comparison = receipts.comparison
    old = {item.key for item in receipts.earlier.findings or ()}
    new = {item.key for item in receipts.later.findings or ()}
    statuses = {item.key: item.status for item in comparison.items}
    counts = Counter(statuses.values())
    summary = comparison.summary
    tallied = (counts["still_present"], counts["no_longer_present"], counts["new"])
    return (
        len(statuses) != len(comparison.items)
        or statuses != _expected(old, new, comparable=comparison.comparable)
        or tallied != (summary.still_present, summary.no_longer_present, summary.new)
        or counts["not_comparable"] != summary.not_comparable
    )


def _details_differ(receipts: _Receipts) -> bool:
    old = {item.key: item for item in receipts.earlier.findings or ()}
    new = {item.key: item for item in receipts.later.findings or ()}
    for item in receipts.comparison.items:
        before, after = old.get(item.key), new.get(item.key)
        finding = after or before
        gone = item.status == "no_longer_present"
        others = new if gone else old
        if (
            finding is None
            or item.rule != finding.rule
            or item.splits_before != (before.splits if before else ())
            or (not gone and item.splits_now != (after.splits if after else ()))
            or gone != (item.reason is not None)
            or (item.reason == "single_split" and len(item.splits_now) != 1)
            or (item.related_keys and item.status not in {"new", "no_longer_present"})
            or any(key not in others for key in item.related_keys)
        ):
            return True
    return False


def _inventory(earlier: BaselineReceipt, later: BaselineReceipt) -> str:
    if earlier.inventory is None or later.inventory is None:
        return "unknown"
    return "same" if earlier.inventory.digest == later.inventory.digest else "different"


def _count_differs(earlier: BaselineReceipt, comparison: _Comparison) -> bool:
    if "baseline_sample_count" not in comparison.model_fields_set:
        return False
    expected = None if earlier.inventory is None else earlier.inventory.sample_count
    return comparison.baseline_sample_count != expected


def _disagreements(receipts: _Receipts) -> tuple[str, ...]:
    earlier, comparison = receipts.earlier, receipts.comparison
    found: list[str] = []
    reasons = comparability(earlier, receipts.checks)
    if comparison.comparable == bool(reasons):
        found.append("comparable")
    if {reason.code for reason in reasons} != {reason.code for reason in comparison.reasons}:
        found.append("reasons")
    if _statuses_differ(receipts):
        found.append("statuses")
    elif _details_differ(receipts):
        found.append("findings")
    inventory = _inventory(earlier, receipts.later)
    if comparison.inventory != inventory or _count_differs(earlier, comparison):
        found.append("inventory")
    return tuple(found)


def _report(comparison: _Comparison) -> RecheckReport:
    # Notes and next steps do not form part of a case. Keep only the typed comparison data.
    values = comparison.model_dump(exclude={"items"})
    values["items"] = [
        {**item.model_dump(), "note": "", "next_step": ""} for item in comparison.items
    ]
    return RecheckReport.model_validate({**values, "next_step": ""})


def _agreed(values: set[str]) -> str:
    # A duplicated row can hold the only recorded answer, or two incompatible ones.
    known = values - {"unknown"}
    return known.pop() if len(known) == 1 else "unknown"


def _carry(finding: CaseFinding, people: list[CaseFinding]) -> CaseFinding:
    verdict = _agreed({item.verdict for item in people})
    cause = "unknown"
    if finding.status == "no_longer_present":
        cause = _agreed({item.cause for item in people})
    return finding.model_copy(update={"verdict": verdict, "cause": cause})


def _rebuild(case: CaseRecord, receipts: _Receipts) -> CaseRecord | None:
    earlier, later = case.before, case.after
    try:
        rebuilt = build_case(
            case.tool,
            case_revision(earlier.label, earlier.source, earlier.receipt, receipts.before),
            case_revision(later.label, later.source, later.receipt, receipts.after),
            _report(receipts.comparison),
            case.dataset,
        )
    except (ValidationError, ModelValidationError):
        return None
    people: dict[str, list[CaseFinding]] = defaultdict(list)
    for item in case.findings:
        people[item.key].append(item)
    findings = tuple(_carry(item, people[item.key]) for item in rebuilt.findings)
    return rebuilt.model_copy(update={"findings": findings, "review": case.review})


def _changed(model: BoundaryModel, rebuilt: BoundaryModel, names: tuple[str, ...]) -> list[str]:
    mine = model.model_dump(include=set(names))
    theirs = rebuilt.model_dump(include=set(names))
    return [name for name in names if mine.get(name) != theirs.get(name)]


def _present(finding: CaseFinding) -> tuple[str, ...]:
    # An older case.json may lack a field that has a default; compare it only when written.
    return tuple(name for name in _FINDING if name in finding.model_fields_set)


def _finding_changes(
    findings: tuple[CaseFinding, ...], rebuilt: tuple[CaseFinding, ...]
) -> list[str]:
    expected = {item.key: item for item in rebuilt}
    seen = Counter(item.key for item in findings)
    changed = sum(
        bool(_changed(item, expected[item.key], _present(item)))
        for item in findings
        if item.key in expected
    )
    counts = (
        ("missing", sum(key not in seen for key in expected)),
        ("not in the receipts", sum(n for key, n in seen.items() if key not in expected)),
        ("repeated", sum(n - 1 for key, n in seen.items() if key in expected)),
        ("changed", changed),
    )
    return [f"findings: {count} {label}" for label, count in counts if count]


def machine_differences(case: CaseRecord, rebuilt: CaseRecord) -> tuple[str, ...]:
    """Name each machine-written part of a case that differs from its rebuild, never a value."""
    found = _changed(case, rebuilt, _RECORD)
    for side, mine, theirs in (
        ("before", case.before, rebuilt.before),
        ("after", case.after, rebuilt.after),
    ):
        found += [f"{side}.{name}" for name in _changed(mine, theirs, _REVISION)]
    found += _finding_changes(case.findings, rebuilt.findings)
    return tuple(found)


def _check(case: CaseRecord, before: ReceiptRead, after: ReceiptRead) -> _Outcome:
    states = {before[0], after[0]}
    if "mismatch" in states:
        return "evidence_mismatch", (), case
    if states & {"missing", "invalid_reference"}:
        return "evidence_missing", (), case
    receipts = _receipts(before, after)
    disagree = () if receipts is None else _disagreements(receipts)
    if disagree:
        return "receipts_disagree", disagree, case
    restored = None if receipts is None else _rebuild(case, receipts)
    if restored is None:
        return "digest_only", (), case
    differs = machine_differences(case, restored)
    return ("case_edited" if differs else "rebuilt"), differs, restored


def _copies(read: ReceiptRead) -> dict[str, int]:
    state, data = read
    if state != "verified" or data is None:
        return {}
    return {item.key: len(item.locations) for item in parse_baseline(data).findings or ()}


def check_case(
    source: str, data: bytes, case: CaseRecord, before: ReceiptRead, after: ReceiptRead
) -> SummaryInput:
    """Count a case only when its two receipts rebuild every machine-written field it holds.

    ``before`` and ``after`` pair each receipt's evidence state with its bytes, which are
    ``None`` when the file is missing or its recorded name is not a plain file name. A case
    whose fields differ keeps the rebuild, with people's records carried over, as its ``case``
    so the command can offer it as a restored copy.
    """
    check, differs, counted = _check(case, before, after)
    return SummaryInput(
        source=source,
        case_sha256=hashlib.sha256(data).hexdigest(),
        case=counted,
        check=check,
        differs=differs,
        evidence_before=before[0],
        evidence_after=after[0],
        copies_before=_copies(before),
        copies_after=_copies(after),
    )


def invalid_case(source: str, data: bytes, problems: tuple[str, ...]) -> SummaryInvalid:
    """Keep an invalid case.json in the summary under the dataset it claims, when readable."""
    try:
        dataset = dataset_label(_Claimed.model_validate_json(data).dataset)
    except (ValidationError, ModelValidationError):
        dataset = None
    return SummaryInvalid(
        source=source,
        case_sha256=hashlib.sha256(data).hexdigest(),
        dataset=dataset,
        problems=problems,
    )
