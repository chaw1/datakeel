# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Count what counted pairs measured and what people recorded about it.

Both counts read merged issues and pairs only, so set-aside case files and pairs that are not
counted never reach them.
"""

from collections import Counter
from collections.abc import Sequence

from datakeel.delivery.audit_models import AbsenceReason
from datakeel.delivery.recheck_summary_models import (
    MergedCause,
    MergedCoverage,
    MergedFixNote,
    MergedVerdict,
    SummaryIssue,
    SummaryMeasured,
    SummaryPair,
    SummaryRecorded,
)

_MULTI_COPY = 2
_REASONS: tuple[AbsenceReason, ...] = ("single_split", "content_absent", "not_matched")
_CAUSES: tuple[MergedCause, ...] = (
    "removed",
    "rewritten",
    "moved",
    "unexplained",
    "unknown",
    "conflict",
)
_VERDICTS: tuple[MergedVerdict, ...] = ("true_leak", "not_a_leak", "unknown", "conflict")
_COVERAGE: tuple[MergedCoverage, ...] = ("complete", "partial", "unknown", "conflict")
_FIX_NOTES: tuple[MergedFixNote, ...] = (
    "consistent",
    "inconsistent",
    "no_fix_note",
    "unknown",
    "conflict",
)


def measured(issues: Sequence[SummaryIssue]) -> SummaryMeasured:
    """Count machine observations of merged issues; no human record changes these numbers."""
    seen = [observation for issue in issues for observation in issue.observations]
    statuses = Counter(observation.status for observation in seen)
    gone = [observation for observation in seen if observation.status == "no_longer_present"]
    reasons = Counter(observation.reason for observation in gone)
    copies = [issue.copies for issue in issues if issue.copies is not None]
    return SummaryMeasured(
        issues=len(issues),
        present_now=sum(issue.now == "present" for issue in issues),
        still_present=statuses["still_present"],
        no_longer_present=statuses["no_longer_present"],
        new=statuses["new"],
        single_split=reasons["single_split"],
        content_absent=reasons["content_absent"],
        not_matched=reasons["not_matched"],
        no_longer_present_with_related_new=sum(bool(item.related_keys) for item in gone),
        cross_rule_issues=sum(issue.cross_rule for issue in issues),
        copies_located=sum(copies),
        copies_unknown=len(issues) - len(copies),
        multi_copy_issues=sum(count > _MULTI_COPY for count in copies),
    )


def recorded(pairs: Sequence[SummaryPair], issues: Sequence[SummaryIssue]) -> SummaryRecorded:
    """Count people's verdicts, causes and review answers over counted pairs."""
    verdicts = Counter(issue.verdict for issue in issues)
    gone = Counter(
        (observation.reason, observation.cause)
        for issue in issues
        for observation in issue.observations
        if observation.status == "no_longer_present"
    )
    counted = [pair for pair in pairs if pair.counted]
    coverage = Counter(
        side for pair in counted for side in (pair.coverage_before, pair.coverage_after)
    )
    notes = Counter(pair.fix_note for pair in counted)
    causes: dict[AbsenceReason, dict[MergedCause, int]] = {
        reason: {cause: gone[reason, cause] for cause in _CAUSES} for reason in _REASONS
    }
    return SummaryRecorded(
        verdicts={value: verdicts[value] for value in _VERDICTS},
        causes=causes,
        coverage={value: coverage[value] for value in _COVERAGE},
        fix_note={value: notes[value] for value in _FIX_NOTES},
    )
