# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Match a current suspicion to an earlier, explicitly linked annotation change."""

from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from heapq import nsmallest

from datakeel.annotation_qa.precedents_rules import advice, changed_field, rule_field, same_policy
from datakeel.core.annotation_models import (
    AnnotationBatch,
    AnnotationFinding,
    AnnotationRecord,
    FindingCode,
    NearDuplicatePair,
)
from datakeel.core.annotation_precedents import (
    AnnotationField,
    AnnotationPrecedent,
    AnnotationPrecedents,
    AnnotationPrecedentsParams,
    InspectionCounts,
    InspectionStatus,
    PrecedentStatus,
)
from datakeel.core.annotation_sampling import AnnotationQualityOverview, AnnotationQualityReport

type _Key = tuple[FindingCode, AnnotationField]
type _Checks = dict[tuple[str, str], dict[bool, tuple[datetime, str]]]


@dataclass(frozen=True)
class _Panel:
    report: AnnotationQualityReport
    relations: tuple[NearDuplicatePair, ...]
    records: dict[tuple[str, str], AnnotationRecord]
    reviewers: Counter[str]
    findings: dict[str, AnnotationFinding]


@dataclass(frozen=True)
class _Case:
    before: str
    after: str
    time: datetime
    finding: AnnotationFinding
    status: InspectionStatus
    inspections: tuple[str, ...]


def _checks(overview: AnnotationQualityOverview, panels: dict[str, _Panel]) -> _Checks:
    """Index the earliest signed observation of each verdict on each original sample."""
    checks: _Checks = defaultdict(dict)
    for inspection in overview.inspections:
        panel = panels.get(inspection.batch_id)
        if (
            panel is None
            or inspection.dataset_id != overview.dataset_id
            or inspection.version_id != overview.version_id
            or inspection.created_at <= panel.report.created_at
        ):
            continue
        evidence = (inspection.created_at, inspection.id)
        for check in inspection.checks:
            seen = checks[inspection.batch_id, check.sample_id]
            seen[check.defective] = min(evidence, seen.get(check.defective, evidence))
    return checks


def _verdict(
    checks: _Checks, batch_id: str, sample_id: str, cutoff: datetime
) -> tuple[InspectionStatus, tuple[str, ...]]:
    observed = {
        status: identifier
        for status, (time, identifier) in checks.get((batch_id, sample_id), {}).items()
        if time < cutoff
    }
    if len(observed) > 1:
        return "conflicting", (observed[True], observed[False])
    if not observed:
        return "not_inspected", ()
    return "defective" if True in observed else "not_defective", tuple(observed.values())


def _changes(before: _Panel, after: _Panel) -> Iterator[tuple[_Key, AnnotationFinding]]:
    """A finding must disappear on that sample and its own reviewed field must change."""
    comparison = after.report.comparison
    if (
        comparison is None
        or before.report.created_at >= after.report.created_at
        or before.relations != after.relations
    ):
        return
    blocked = {
        (item.sample_id, item.code)
        for group in (after.report.result.findings, comparison.remaining, comparison.unassessed)
        for item in group
    }
    retained = Counter(identity[0] for identity in after.records if identity in before.records)
    seen: set[tuple[str, str, _Key]] = set()
    for old in comparison.corrected:
        field = rule_field(old)
        if (
            field is None
            or retained[old.sample_id] != before.reviewers[old.sample_id]
            or (old.sample_id, old.code) in blocked
            or before.findings.get(old.finding_id) != old
        ):
            continue
        key = (old.code, field)
        identity = (old.sample_id, old.annotator_id)
        if (*identity, key) in seen:
            continue
        seen.add((*identity, key))
        a, b = before.records.get(identity), after.records.get(identity)
        if a and b and changed_field(a, b, old.code, field):
            yield key, old


def _rank(case: _Case) -> tuple[bool, float, str, str, str]:
    """Prefer direct sample evidence, then the most recent completed repair."""
    return (
        case.status != "defective",
        -case.time.timestamp(),
        case.before,
        case.after,
        case.finding.finding_id,
    )


class _Pool:
    """Index all eligible pairs once so each target can exclude itself in constant time."""

    def __init__(self, cases: Mapping[tuple[str, str], _Case]) -> None:
        self.counts: Counter[InspectionStatus] = Counter()
        self.by_sample: dict[str, Counter[InspectionStatus]] = defaultdict(Counter)
        best: dict[str, _Case] = {}
        for (_, sample_id), case in cases.items():
            self.counts[case.status] += 1
            self.by_sample[sample_id][case.status] += 1
            if sample_id not in best or _rank(case) < _rank(best[sample_id]):
                best[sample_id] = case
        self.examples = nsmallest(2, best.values(), key=_rank)

    def counts_except(self, sample_id: str) -> InspectionCounts:
        counts = self.counts - self.by_sample.get(sample_id, Counter())
        return InspectionCounts(
            defective=counts["defective"],
            not_defective=counts["not_defective"],
            conflicting=counts["conflicting"],
            not_inspected=counts["not_inspected"],
        )


def _pools(overview: AnnotationQualityOverview, panels: dict[str, _Panel]) -> dict[_Key, _Pool]:
    checks = _checks(overview, panels)
    groups: dict[_Key, dict[tuple[str, str], _Case]] = defaultdict(dict)
    for after in panels.values():
        before = panels.get(after.report.rework_of or "")
        if not before:
            continue
        for key, old in _changes(before, after):
            pair = (before.report.id, old.sample_id)
            time = after.report.created_at
            status, ids = _verdict(checks, *pair, time)
            case = _Case(before.report.id, after.report.id, time, old, status, ids)
            previous = groups[key].get(pair)
            if previous is None or (time, case.after) > (previous.time, previous.after):
                groups[key][pair] = case
    return {key: _Pool(group) for key, group in groups.items()}


def _eligible(
    overview: AnnotationQualityOverview,
    batches: Mapping[str, AnnotationBatch],
    current: AnnotationQualityReport,
) -> dict[str, _Panel]:
    target = batches.get(current.id)
    if target is None:
        return {}
    return {
        report.id: _Panel(
            report,
            batch.near_duplicates,
            {(item.sample_id, item.annotator_id): item for item in batch.annotations},
            Counter(item.sample_id for item in batch.annotations),
            {item.finding_id: item for item in report.result.findings},
        )
        for report in overview.batches
        if report.dataset_id == current.dataset_id
        and report.version_id == current.version_id
        and (batch := batches.get(report.id)) is not None
        and same_policy(batch, target)
    }


def _match(
    target: AnnotationFinding,
    current: _Panel,
    pools: dict[_Key, _Pool],
) -> AnnotationPrecedent | None:
    field = rule_field(target)
    record = current.records.get((target.sample_id, target.annotator_id))
    if field is None or record is None or getattr(record, field) is None:
        return None
    group = pools.get((target.code, field))
    if group is None:
        return None
    case = next((c for c in group.examples if c.finding.sample_id != target.sample_id), None)
    if case is None:
        return None
    english, chinese = advice(target.code)
    return AnnotationPrecedent(
        code=target.code,
        sample_id=target.sample_id,
        finding_id=target.finding_id,
        previous_batch_id=case.before,
        previous_sample_id=case.finding.sample_id,
        previous_finding_id=case.finding.finding_id,
        reworked_batch_id=case.after,
        timing="same_rework" if case.after == current.report.id else "prior_rework",
        changed_fields=(field,),
        inspection_status=case.status,
        inspection_ids=case.inspections,
        inspection_counts=group.counts_except(target.sample_id),
        advice=english,
        advice_zh=chinese,
    )


def _status(
    overview: AnnotationQualityOverview, params: AnnotationPrecedentsParams
) -> PrecedentStatus | None:
    if overview.version_id is None:
        return "no_version"
    if overview.dataset_id != params.dataset_id or (
        params.version_id is not None and overview.version_id != params.version_id
    ):
        return "ambiguous"
    current = overview.latest
    if current is None:
        return "no_batch" if not overview.batches else "ambiguous"
    if (
        current.dataset_id != overview.dataset_id
        or current.version_id != overview.version_id
        or len({report.id for report in overview.batches}) != len(overview.batches)
        or any(
            report.created_at >= current.created_at and report.id != current.id
            for report in overview.batches
        )
        or current not in overview.batches
    ):
        return "ambiguous"
    return None


def annotation_precedents(
    overview: AnnotationQualityOverview,
    batches: Mapping[str, AnnotationBatch],
    params: AnnotationPrecedentsParams,
) -> AnnotationPrecedents:
    """Return one different-sample example per matched finding and retain contrary counts."""
    status = _status(overview, params)
    current = overview.latest
    if status or current is None:
        return AnnotationPrecedents(
            dataset_id=params.dataset_id,
            version_id=overview.version_id,
            status=status or "no_batch",
        )
    panels = _eligible(overview, batches, current)
    pools = _pools(overview, panels)
    findings = [
        item for item in current.result.findings if params.code is None or item.code == params.code
    ]
    contrary: set[FindingCode] = set()
    conflicts: set[FindingCode] = set()
    count = 0
    shown: list[AnnotationPrecedent] = []
    if panel := panels.get(current.id):
        for finding in findings:
            match = _match(finding, panel, pools)
            if match is None:
                continue
            count += 1
            if match.inspection_counts.not_defective:
                contrary.add(match.code)
            if match.inspection_counts.conflicting:
                conflicts.add(match.code)
            if len(shown) < params.limit:
                shown.append(match)
    return AnnotationPrecedents(
        dataset_id=params.dataset_id,
        version_id=overview.version_id,
        batch_id=current.id,
        status="matched" if count else "no_match" if findings else "no_findings",
        finding_count=len(findings),
        match_count=count,
        matches=tuple(shown),
        counterexample_codes=tuple(sorted(contrary)),
        conflicting_codes=tuple(sorted(conflicts)),
        truncated=count > len(shown),
        history_truncated=any(
            report.id not in batches
            or (report.rework_of is not None and report.rework_of not in batches)
            for report in overview.batches
        ),
    )
