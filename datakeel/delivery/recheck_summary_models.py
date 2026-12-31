# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Contracts for summarizing several reviewed recheck cases.

Machine observations (``measured``) and human records (``recorded``) are separate blocks and
never feed each other. ``unknown`` and ``conflict`` are counted on their own, never as an answer.
"""

from typing import Literal

from pydantic import Field

from datakeel.core.models import BoundaryModel
from datakeel.delivery.audit_models import AbsenceReason, RecheckStatus
from datakeel.delivery.recheck_case import CaseRecord, InstalledFrom

SUMMARY_NOTICE = (
    "Internal summary for the receiving team; do not send it or summary.md to a supplier. "
    "Writing it only means the cases were merged: it is not a quality grade, an acceptance or "
    "a payment decision, and results from fictional samples are not evidence about real data."
)

# ``verified``: the bytes match the recorded SHA-256 and read as an audit receipt;
# ``unreadable``: the digest matches but the bytes are not a receipt; ``not_checked``: the
# case.json naming the receipt could not be read.
EvidenceState = Literal[
    "verified", "unreadable", "missing", "mismatch", "invalid_reference", "not_checked"
]
# Why a case file is set aside: nothing in it is counted until a person fixes it.
SetAside = Literal[
    "case_invalid",
    "case_edited",
    "receipts_disagree",
    "evidence_mismatch",
    "evidence_missing",
    "digest_only",
]
SET_ASIDE: tuple[SetAside, ...] = (
    "case_invalid",
    "case_edited",
    "receipts_disagree",
    "evidence_mismatch",
    "evidence_missing",
    "digest_only",
)
# ``rebuilt``: every machine-written field of case.json equals what its two receipts rebuild.
CaseCheck = Literal["rebuilt"] | SetAside
MergedVerdict = Literal["true_leak", "not_a_leak", "unknown", "conflict"]
MergedCause = Literal["removed", "rewritten", "moved", "unexplained", "unknown", "conflict"]
MergedCoverage = Literal["complete", "partial", "unknown", "conflict"]
MergedFixNote = Literal["consistent", "inconsistent", "no_fix_note", "unknown", "conflict"]
IssueNow = Literal["present", "not_present"]
DatasetStatus = Literal[
    "confirmed",
    "conflict",
    "machine_only",
    "rejected",
    "none_found",
    "no_conclusion",
    "incomplete",
]
OpenKind = Literal[
    "case_invalid",
    "case_edited",
    "receipts_disagree",
    "evidence_mismatch",
    "evidence_missing",
    "digest_only",
    "verdict_conflict",
    "cause_conflict",
    "review_conflict",
    "results_differ",
    "label_conflict",
    "dataset_unnamed",
    "not_comparable",
    "unreviewed",
    "cause_unknown",
    "review_unknown",
]
# Open items are listed in this order: set-aside case files, contradictions, missing
# comparisons, then missing human records. The first item is what to do first next round.
OPEN_ORDER: tuple[OpenKind, ...] = (
    *SET_ASIDE,
    "verdict_conflict",
    "cause_conflict",
    "review_conflict",
    "results_differ",
    "label_conflict",
    "dataset_unnamed",
    "not_comparable",
    "unreviewed",
    "cause_unknown",
    "review_unknown",
)


class SummaryInput(BoundaryModel):
    """One imported case.json and what its folder held; the command reads, the summary judges.

    ``source`` is the case folder name, never a path. When ``check`` is ``rebuilt`` or
    ``case_edited``, ``case`` holds the machine fields rebuilt from the two receipts with the
    people's records carried over by finding key; otherwise it is the case as read. Only
    ``rebuilt`` imports are counted. Copy counts come only from verified receipts.
    """

    source: str
    case_sha256: str
    case: CaseRecord
    check: CaseCheck
    differs: tuple[str, ...] = ()
    evidence_before: EvidenceState
    evidence_after: EvidenceState
    copies_before: dict[str, int] = Field(default_factory=dict)
    copies_after: dict[str, int] = Field(default_factory=dict)


class SummaryInvalid(BoundaryModel):
    """A case.json that could be read but is not a valid case; ``problems`` name no values.

    ``dataset`` is what the file claims, read leniently, so the claimed dataset gets no
    all-clear answer while the file is set aside.
    """

    source: str
    case_sha256: str
    dataset: str | None
    problems: tuple[str, ...]


class SummaryTool(BoundaryModel):
    """Name the program, version and install origin that wrote the summary."""

    name: Literal["datakeel"] = "datakeel"
    version: str
    installed_from: InstalledFrom = "unknown"
    command: Literal["recheck-summary"] = "recheck-summary"


class SummaryImport(BoundaryModel):
    """One imported case file, the pair it belongs to and whether its receipts back it.

    ``check`` other than ``rebuilt`` sets the file aside; ``differs`` names the fields or
    problems found, never their values. ``pair`` is null when case.json could not be read.
    """

    ref: str
    source: str
    case_sha256: str
    pair: str | None
    dataset: str | None
    duplicate: bool
    check: CaseCheck
    differs: tuple[str, ...]
    evidence_before: EvidenceState
    evidence_after: EvidenceState


class SummaryPair(BoundaryModel):
    """One dataset revision pair; imports of the same pair are merged into one.

    Revisions are identified by inventory digest (or, without one, by receipt digest); labels
    are only shown. ``counted`` is false when the pair is not comparable, none of its imports
    was rebuilt from its receipts (``case_set_aside``) or its rebuilt imports disagree.
    """

    ref: str
    dataset: str | None
    before_label: str | None
    after_label: str | None
    before_revision: str
    after_revision: str
    imports: tuple[str, ...]
    comparable: bool
    counted: bool
    latest: bool
    reasons: tuple[str, ...]
    scope: str | None
    findings: int = Field(ge=0)
    coverage_before: MergedCoverage
    coverage_after: MergedCoverage
    fix_note: MergedFixNote


class SummaryObservation(BoundaryModel):
    """What one counted pair measured for an issue, with the people's record for that pair."""

    pair: str
    imports: tuple[str, ...]
    status: RecheckStatus
    reason: AbsenceReason | None
    related_keys: tuple[str, ...]
    copies: int | None
    verdict: MergedVerdict
    cause: MergedCause


class SummaryIssue(BoundaryModel):
    """One finding key within one dataset, however many pairs, imports or copies show it."""

    dataset: str | None
    key: str
    rule: str
    now: IssueNow
    verdict: MergedVerdict
    copies: int | None
    related: tuple[str, ...]
    cross_rule: bool
    observations: tuple[SummaryObservation, ...]


class SummaryDataset(BoundaryModel):
    """Answer per dataset whether a cross-split duplicate is confirmed by a person.

    ``set_aside`` counts the dataset's case files that were not counted. While there is one, an
    answer that would ask for no fix (``none_found``, ``rejected`` or ``no_conclusion``) is
    ``incomplete`` instead, so a broken file never reads as a clean dataset.
    """

    dataset: str | None
    status: DatasetStatus
    pairs: int = Field(ge=0)
    counted_pairs: int = Field(ge=0)
    set_aside: int = Field(ge=0)
    issues: int = Field(ge=0)
    present_now: int = Field(ge=0)
    true_leak: int = Field(ge=0)
    true_leak_present_now: int = Field(ge=0)
    not_a_leak: int = Field(ge=0)
    unknown: int = Field(ge=0)
    conflict: int = Field(ge=0)


class SummaryMeasured(BoundaryModel):
    """Machine observations over counted pairs only; no human record changes these numbers."""

    issues: int = Field(ge=0)
    present_now: int = Field(ge=0)
    still_present: int = Field(ge=0)
    no_longer_present: int = Field(ge=0)
    new: int = Field(ge=0)
    single_split: int = Field(ge=0)
    content_absent: int = Field(ge=0)
    not_matched: int = Field(ge=0)
    no_longer_present_with_related_new: int = Field(ge=0)
    cross_rule_issues: int = Field(ge=0)
    copies_located: int = Field(ge=0)
    copies_unknown: int = Field(ge=0)
    multi_copy_issues: int = Field(ge=0)


class SummaryRecorded(BoundaryModel):
    """People's records over counted pairs; denominators are the measured counts above.

    ``verdicts`` counts issues, ``causes`` counts each no-longer-present observation by the
    machine reason it carried, and ``coverage`` counts both sides of every counted pair.
    """

    verdicts: dict[MergedVerdict, int]
    causes: dict[AbsenceReason, dict[MergedCause, int]]
    coverage: dict[MergedCoverage, int]
    fix_note: dict[MergedFixNote, int]


class SummaryUncounted(BoundaryModel):
    """Pairs that give no conclusion, set-aside case files, and the human records left out.

    ``findings`` counts keys of pairs that are not counted; the recorded verdicts and causes
    also include set-aside case files of counted pairs.
    """

    pairs: int = Field(ge=0)
    case_files: int = Field(ge=0)
    findings: int = Field(ge=0)
    verdicts_recorded: int = Field(ge=0)
    causes_recorded: int = Field(ge=0)


class SummaryOpenItem(BoundaryModel):
    """One unfinished piece of work, pointing back to pairs, imports, labels or finding keys."""

    kind: OpenKind
    dataset: str | None
    count: int = Field(ge=1)
    refs: tuple[str, ...]


class SummaryRecord(BoundaryModel):
    """A deterministic summary of reviewed recheck cases; it audits no data itself."""

    summary_version: Literal[1] = 1
    audience: Literal["internal"] = "internal"
    notice: str = SUMMARY_NOTICE
    tool: SummaryTool
    imports: tuple[SummaryImport, ...]
    pairs: tuple[SummaryPair, ...]
    scopes: dict[str, int]
    datasets: tuple[SummaryDataset, ...]
    issues: tuple[SummaryIssue, ...]
    measured: SummaryMeasured
    recorded: SummaryRecorded
    uncounted: SummaryUncounted
    open_items: tuple[SummaryOpenItem, ...]
