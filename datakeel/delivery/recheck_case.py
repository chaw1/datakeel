# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Record one resubmission recheck as a traceable case whose human judgements start unknown.

Nothing here audits data. Both sides are ``audit --json`` receipts from the existing engine;
this module only binds them to revision labels and receipt digests, and keeps every
judgement that needs a person (is a finding real, do the supplier's change notes match, does
the local copy hold the whole revision) as ``unknown`` until someone records it.
"""

import hashlib
import re
from collections import Counter
from importlib.metadata import PackageNotFoundError, distribution
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, Field, model_validator

from datakeel.core.errors import ValidationError
from datakeel.core.models import BoundaryModel
from datakeel.core.training_models import SplitName
from datakeel.delivery.audit_models import (
    AbsenceReason,
    AuditFormat,
    RecheckReason,
    RecheckReport,
    RecheckStatus,
    RecheckSummary,
)
from datakeel.delivery.audit_recheck import parse_baseline

LABEL_LIMIT = 100
RevisionSource = Literal["dataset", "receipt"]
Verdict = Literal["unknown", "true_leak", "not_a_leak"]
# What a person learned about a finding that stopped appearing. The engine never sets it:
# a missing fingerprint or a single remaining split does not say which of these happened.
Cause = Literal["unknown", "removed", "rewritten", "moved", "unexplained"]
FixNoteAnswer = Literal["unknown", "consistent", "inconsistent", "no_fix_note"]
CoverageAnswer = Literal["unknown", "complete", "partial"]
# "source" covers checkouts, local wheels and VCS installs: a build that may carry options the
# published release of the same version number does not have.
InstalledFrom = Literal["package_index", "source", "unknown"]
CASE_NOTICE = (
    "Internal record for the receiving team: keep it with the review checklist and both "
    "receipts, and send the supplier only the reviewed return note. comparable=true means the "
    "two receipts could be compared, not that the revision is accepted; every verdict, cause "
    "and review answer stays unknown until a person records it."
)
_DRIVE = re.compile(r"[A-Za-z]:[\\/]")


def _printable(value: str) -> str | None:
    label = value.strip()
    if (
        not label
        or len(label) > LABEL_LIMIT
        or not label.isprintable()
        or label.startswith(("/", "~", "\\"))
        or _DRIVE.match(label)
    ):
        return None
    return label


def _checked_label(value: str) -> str:
    label = _printable(value)
    if label is None:
        message = "Use a short printable name without a local path"
        raise ValueError(message)
    return label


type _Label = Annotated[str, AfterValidator(_checked_label)]


class CaseChecks(BoundaryModel):
    """The checked scope one receipt recorded; receipts compare only under identical scope."""

    fingerprint_version: int
    signals: tuple[str, ...]
    image_threshold: int
    text_threshold: int
    coverage: str


class CaseRevision(BoundaryModel):
    """Identify one side by label, receipt digest and content inventory, never by a path.

    ``label`` is null when nobody named the revision; the inventory digest still binds the
    side to its content and split assignment.
    """

    label: _Label | None
    source: RevisionSource
    receipt: str
    receipt_sha256: str
    format: str | None
    sample_count: int | None
    splits: dict[str, int] | None
    unassigned_count: int | None
    leakage_status: str
    inventory_digest: str | None
    finding_count: int | None
    checks: CaseChecks | None


def installed_from() -> InstalledFrom:
    """Tell an index install from a local build, whose options may be unreleased.

    Installers record ``direct_url.json`` (PEP 610) for path, URL and VCS installs and never
    for a name-and-version install from an index.
    """
    try:
        found = distribution("datakeel")
    except PackageNotFoundError:
        return "unknown"
    return "package_index" if found.read_text("direct_url.json") is None else "source"


class CaseTool(BoundaryModel):
    """Name the program, version, install origin and options that produced the case."""

    name: Literal["datakeel"] = "datakeel"
    version: str
    installed_from: InstalledFrom = "unknown"
    command: Literal["recheck-case"] = "recheck-case"
    mode: Literal["leakage_only"] = "leakage_only"
    format_option: AuditFormat


class CaseFinding(BoundaryModel):
    """One finding's status by content key; a person replaces ``verdict`` after looking.

    ``cause`` is recorded only for a finding that is no longer present: ``removed`` (copies
    deleted), ``rewritten`` (content edited or re-encoded), ``moved`` (copies reassigned to one
    split) or ``unexplained`` (asked, but nobody could say).
    """

    key: str
    rule: str
    status: RecheckStatus
    reason: AbsenceReason | None = None
    splits_before: tuple[SplitName, ...] = ()
    splits_now: tuple[SplitName, ...] = ()
    related_keys: tuple[str, ...] = ()
    verdict: Verdict = "unknown"
    cause: Cause = "unknown"

    @model_validator(mode="after")
    def check_cause(self) -> Self:
        """Refuse a cause on a finding that did not stop appearing."""
        if self.cause != "unknown" and self.status != "no_longer_present":
            message = "cause is recorded only for no_longer_present findings; keep it unknown"
            raise ValueError(message)
        return self


class CaseMeasured(BoundaryModel):
    """Counts this run measured; absent when the receipts are not comparable."""

    baseline_findings: int = Field(ge=0)
    current_findings: int = Field(ge=0)
    still_present: int = Field(ge=0)
    no_longer_present: int = Field(ge=0)
    new: int = Field(ge=0)
    single_split: int = Field(ge=0)
    content_absent: int = Field(ge=0)
    not_matched: int = Field(ge=0)
    no_longer_present_with_related_new: int = Field(ge=0)


class CaseReview(BoundaryModel):
    """Judgements Datakeel cannot make; ``unknown`` is never counted as either answer."""

    coverage_before: CoverageAnswer = "unknown"
    coverage_after: CoverageAnswer = "unknown"
    fix_note_consistency: FixNoteAnswer = "unknown"


class CaseRecord(BoundaryModel):
    """A strict record of one recheck; people edit ``review``, each ``verdict`` and ``cause``.

    ``dataset`` names the dataset both revisions belong to; ``recheck-summary`` merges cases
    by it. Older cases without it still load, and a person may add it afterwards. ``audience``
    and ``notice`` travel with the file so nobody reads it as an acceptance or forwards it.
    """

    case_version: Literal[1] = 1
    audience: Literal["internal"] = "internal"
    notice: str = CASE_NOTICE
    dataset: _Label | None = None
    tool: CaseTool
    before: CaseRevision
    after: CaseRevision
    comparable: bool
    reasons: tuple[RecheckReason, ...]
    inventory: Literal["same", "different", "unknown"]
    summary: RecheckSummary
    measured: CaseMeasured | None
    findings: tuple[CaseFinding, ...]
    review: CaseReview = Field(default_factory=CaseReview)


def revision_label(value: str | None) -> str | None:
    """Accept a short printable revision name; it is shown in the note sent to the supplier."""
    if value is None:
        return None
    label = _printable(value)
    if label is None:
        message = (
            "Revision labels appear in the return note: use up to 100 printable characters, "
            "such as a dataset name and revision, not a local path"
        )
        raise ValidationError(message)
    return label


def dataset_label(value: str | None) -> str | None:
    """Accept a short printable dataset name used to merge cases in a summary."""
    if value is None:
        return None
    label = _printable(value)
    if label is None:
        message = (
            "Dataset names identify cases in a summary: use up to 100 printable characters, "
            "such as a public dataset name, not a local path"
        )
        raise ValidationError(message)
    return label


def case_revision(
    label: str | None, source: RevisionSource, receipt: str, data: bytes
) -> CaseRevision:
    """Describe one side from the exact receipt bytes kept in the case folder."""
    parsed = parse_baseline(data)
    inventory, checks = parsed.inventory, parsed.checks
    return CaseRevision(
        label=label,
        source=source,
        receipt=receipt,
        receipt_sha256=hashlib.sha256(data).hexdigest(),
        format=parsed.format,
        sample_count=None if inventory is None else inventory.sample_count,
        splits=parsed.splits,
        unassigned_count=parsed.unassigned_count,
        leakage_status=parsed.leakage_status,
        inventory_digest=None if inventory is None else inventory.digest,
        finding_count=None if parsed.findings is None else len(parsed.findings),
        checks=None if checks is None else CaseChecks.model_validate(checks.model_dump()),
    )


def _measured(recheck: RecheckReport) -> CaseMeasured:
    summary = recheck.summary
    gone = [item for item in recheck.items if item.status == "no_longer_present"]
    reasons = Counter(item.reason for item in gone)
    return CaseMeasured(
        baseline_findings=summary.still_present + summary.no_longer_present,
        current_findings=summary.still_present + summary.new,
        still_present=summary.still_present,
        no_longer_present=summary.no_longer_present,
        new=summary.new,
        single_split=reasons["single_split"],
        content_absent=reasons["content_absent"],
        not_matched=reasons["not_matched"],
        no_longer_present_with_related_new=sum(bool(item.related_keys) for item in gone),
    )


def build_case(
    tool: CaseTool,
    before: CaseRevision,
    after: CaseRevision,
    recheck: RecheckReport,
    dataset: str | None = None,
) -> CaseRecord:
    """Copy statuses from the engine's comparison; refuse every count when not comparable."""
    return CaseRecord(
        dataset=dataset,
        tool=tool,
        before=before,
        after=after,
        comparable=recheck.comparable,
        reasons=recheck.reasons,
        inventory=recheck.inventory,
        summary=recheck.summary,
        measured=_measured(recheck) if recheck.comparable else None,
        findings=tuple(
            CaseFinding(
                key=item.key,
                rule=item.rule,
                status=item.status,
                reason=item.reason,
                splits_before=item.splits_before,
                splits_now=item.splits_now,
                related_keys=item.related_keys,
            )
            for item in recheck.items
        ),
    )
