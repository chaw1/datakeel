# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Merge reviewed recheck cases by dataset, revision and finding key without auditing data.

A revision pair counts once however often its case is imported. A finding key is one issue
per dataset however many pairs or copies show it; findings under different rules stay separate
issues that point at each other. Only case files whose machine fields were rebuilt from their
two receipts are counted; every other file is set aside by name, and its dataset gets no
all-clear answer while it is. Pairs that are not comparable, or whose counted imports disagree
on what the engine measured, add no count and none of their human records to the answers.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from typing import Literal

from datakeel.core.errors import ValidationError
from datakeel.delivery.audit_findings import GROUP_RULE
from datakeel.delivery.recheck_case import CaseChecks, CaseFinding, CaseRecord, CaseRevision
from datakeel.delivery.recheck_summary_counts import measured, recorded
from datakeel.delivery.recheck_summary_models import (
    DatasetStatus,
    MergedCause,
    MergedCoverage,
    MergedFixNote,
    MergedVerdict,
    SummaryDataset,
    SummaryImport,
    SummaryInput,
    SummaryInvalid,
    SummaryIssue,
    SummaryObservation,
    SummaryPair,
    SummaryRecord,
    SummaryTool,
    SummaryUncounted,
)
from datakeel.delivery.recheck_summary_open import Entry, open_items

type _Group = tuple[SummaryInput, ...]
type _IssueKey = tuple[str, str]

_PRESENT = frozenset({"still_present", "new"})
# Answers that would ask for no fix; a set-aside case file turns them into ``incomplete``.
_NO_FIX: frozenset[DatasetStatus] = frozenset({"none_found", "rejected", "no_conclusion"})


def revision_id(revision: CaseRevision) -> str:
    """Identify a revision by its inventory digest, or by its receipt digest without one."""
    if revision.inventory_digest is not None:
        return revision.inventory_digest
    return f"receipt:{revision.receipt_sha256}"


def scope_text(checks: CaseChecks | None) -> str | None:
    """Describe a checked scope compactly; equal text means equal checks."""
    if checks is None:
        return None
    return (
        f"fingerprint v{checks.fingerprint_version}; {','.join(sorted(checks.signals))}; "
        f"image<={checks.image_threshold}; text<={checks.text_threshold}"
    )


def _merge[T: str](values: Iterable[T]) -> T | Literal["unknown", "conflict"]:
    known: set[T] = {value for value in values if value != "unknown"}
    if len(known) > 1:
        return "conflict"
    return known.pop() if known else "unknown"


def _pair_key(case: CaseRecord) -> tuple[str, str, str]:
    return case.dataset or "", revision_id(case.before), revision_id(case.after)


def _order(item: SummaryInput) -> tuple[tuple[str, str, str], bool, str, str, str, str, str]:
    # A counted import leads its pair, so the pair shows what its receipts back.
    return (
        _pair_key(item.case),
        item.check != "rebuilt",
        item.case_sha256,
        item.source,
        item.check,
        item.evidence_before,
        item.evidence_after,
    )


def _usable(members: Iterable[SummaryInput]) -> tuple[SummaryInput, ...]:
    return tuple(member for member in members if member.check == "rebuilt")


def _signature(case: CaseRecord) -> tuple[bool, tuple[tuple[str, str, str], ...]]:
    found = sorted((item.key, item.status, item.reason or "") for item in case.findings)
    return case.comparable, tuple(found)


def _groups(inputs: Iterable[SummaryInput]) -> dict[str, _Group]:
    grouped: dict[tuple[str, str, str], list[SummaryInput]] = defaultdict(list)
    for item in sorted(inputs, key=_order):
        grouped[_pair_key(item.case)].append(item)
    return {f"P{number}": tuple(group) for number, group in enumerate(grouped.values(), start=1)}


def _imports(groups: dict[str, _Group]) -> dict[str, tuple[SummaryImport, ...]]:
    members = [
        (ref, index, member) for ref, group in groups.items() for index, member in enumerate(group)
    ]
    result: dict[str, list[SummaryImport]] = defaultdict(list)
    for number, (ref, index, member) in enumerate(members, start=1):
        result[ref].append(
            SummaryImport(
                ref=f"I{number}",
                source=member.source,
                case_sha256=member.case_sha256,
                pair=ref,
                dataset=member.case.dataset,
                duplicate=index > 0,
                check=member.check,
                differs=member.differs,
                evidence_before=member.evidence_before,
                evidence_after=member.evidence_after,
            )
        )
    return {ref: tuple(rows) for ref, rows in result.items()}


def _invalid(invalid: Iterable[SummaryInvalid], start: int) -> tuple[SummaryImport, ...]:
    rows: list[SummaryImport] = []
    seen: set[str] = set()
    ordered = sorted(invalid, key=lambda item: (item.source, item.case_sha256))
    for number, item in enumerate(ordered, start=start):
        rows.append(
            SummaryImport(
                ref=f"I{number}",
                source=item.source,
                case_sha256=item.case_sha256,
                pair=None,
                dataset=item.dataset,
                duplicate=item.case_sha256 in seen,
                check="case_invalid",
                differs=item.problems,
                evidence_before="not_checked",
                evidence_after="not_checked",
            )
        )
        seen.add(item.case_sha256)
    return tuple(rows)


def _pair(ref: str, members: _Group, imports: tuple[SummaryImport, ...]) -> SummaryPair:
    usable = _usable(members)
    first = (usable or members)[0].case
    differ = len({_signature(member.case) for member in usable}) > 1
    reasons = tuple(reason.code for reason in first.reasons)
    if not usable:
        reasons = (*reasons, "case_set_aside")
    reviews = [member.case.review for member in usable]
    before: list[MergedCoverage] = [review.coverage_before for review in reviews]
    after: list[MergedCoverage] = [review.coverage_after for review in reviews]
    notes: list[MergedFixNote] = [review.fix_note_consistency for review in reviews]
    return SummaryPair(
        ref=ref,
        dataset=first.dataset,
        before_label=first.before.label,
        after_label=first.after.label,
        before_revision=revision_id(first.before),
        after_revision=revision_id(first.after),
        imports=tuple(row.ref for row in imports),
        comparable=first.comparable,
        counted=bool(usable) and first.comparable and not differ,
        latest=False,
        reasons=(*reasons, "results_differ") if differ else reasons,
        scope=scope_text(first.after.checks) if first.comparable else None,
        findings=len(first.findings),
        coverage_before=_merge(before),
        coverage_after=_merge(after),
        fix_note=_merge(notes),
    )


def _with_latest(pairs: Sequence[SummaryPair]) -> tuple[SummaryPair, ...]:
    # Only a different successor supersedes a revision. A repeated audit can have the same
    # inventory on both sides without making all previous revisions current again.
    counted = [pair for pair in pairs if pair.counted]
    latest: set[str] = set()
    for dataset in {pair.dataset for pair in counted}:
        own = [pair for pair in counted if pair.dataset == dataset]
        earlier = {
            pair.before_revision for pair in own if pair.before_revision != pair.after_revision
        }
        ends = [pair.ref for pair in own if pair.after_revision not in earlier]
        latest.update(ends or [pair.ref for pair in own])
    return tuple(pair.model_copy(update={"latest": pair.ref in latest}) for pair in pairs)


def _observation(
    pair: tuple[str, tuple[str, ...]], members: _Group, findings: Sequence[CaseFinding]
) -> SummaryObservation:
    first = findings[0]
    gone = first.status == "no_longer_present"
    sides = [item.copies_before if gone else item.copies_after for item in members]
    counts = [copies[first.key] for copies in sides if first.key in copies]
    verdicts: list[MergedVerdict] = [item.verdict for item in findings]
    causes: list[MergedCause] = [item.cause for item in findings]
    return SummaryObservation(
        pair=pair[0],
        imports=pair[1],
        status=first.status,
        reason=first.reason,
        related_keys=first.related_keys,
        copies=counts[0] if counts else None,
        verdict=_merge(verdicts),
        cause=_merge(causes),
    )


def _observed(
    pairs: Sequence[SummaryPair],
    groups: dict[str, _Group],
    imports: dict[str, tuple[SummaryImport, ...]],
) -> dict[_IssueKey, list[tuple[str, SummaryObservation]]]:
    observed: dict[_IssueKey, list[tuple[str, SummaryObservation]]] = defaultdict(list)
    for pair in [item for item in pairs if item.counted]:
        members = _usable(groups[pair.ref])
        refs = tuple(row.ref for row in imports[pair.ref] if row.check == "rebuilt")
        lookups = [{item.key: item for item in member.case.findings} for member in members]
        for finding in members[0].case.findings:
            same = [lookup[finding.key] for lookup in lookups]
            observed[pair.dataset or "", finding.key].append(
                (finding.rule, _observation((pair.ref, refs), members, same))
            )
    return observed


def _contents(key: str, rule: str) -> tuple[str, ...]:
    return () if rule == GROUP_RULE else tuple(key.split(":")[1:])


def _shared(rules: dict[_IssueKey, str]) -> dict[_IssueKey, set[str]]:
    by_content: dict[_IssueKey, set[str]] = defaultdict(set)
    for (dataset, key), rule in rules.items():
        for content in _contents(key, rule):
            by_content[dataset, content].add(key)
    shared: dict[_IssueKey, set[str]] = defaultdict(set)
    for (dataset, key), rule in rules.items():
        for content in _contents(key, rule):
            shared[dataset, key] |= by_content[dataset, content]
    return shared


def _issues(
    observed: dict[_IssueKey, list[tuple[str, SummaryObservation]]], latest: set[str]
) -> tuple[SummaryIssue, ...]:
    rules = {name: entries[0][0] for name, entries in observed.items()}
    shared = _shared(rules)
    issues: list[SummaryIssue] = []
    for (dataset, key), entries in sorted(observed.items()):
        rule = rules[dataset, key]
        seen = tuple(observation for _, observation in entries)
        engine = {other for observation in seen for other in observation.related_keys}
        related = tuple(sorted((engine | shared[dataset, key]) - {key}))
        known = [observation.copies for observation in seen if observation.copies is not None]
        verdicts: list[MergedVerdict] = [item.verdict for item in seen]
        present = any(item.pair in latest and item.status in _PRESENT for item in seen)
        issues.append(
            SummaryIssue(
                dataset=dataset or None,
                key=key,
                rule=rule,
                now="present" if present else "not_present",
                verdict=_merge(verdicts),
                copies=max(known, default=None),
                related=related,
                cross_rule=any(rules.get((dataset, other), rule) != rule for other in related),
                observations=seen,
            )
        )
    return tuple(issues)


def _dataset_status(counted: int, verdicts: Counter[MergedVerdict]) -> DatasetStatus:
    if not counted:
        return "no_conclusion"
    if not verdicts.total():
        return "none_found"
    if verdicts["true_leak"]:
        return "confirmed"
    if verdicts["conflict"]:
        return "conflict"
    return "machine_only" if verdicts["unknown"] else "rejected"


def _datasets(
    pairs: Sequence[SummaryPair], issues: Sequence[SummaryIssue], imports: Sequence[SummaryImport]
) -> tuple[SummaryDataset, ...]:
    aside = Counter(row.dataset or "" for row in imports if row.check != "rebuilt")
    rows: list[SummaryDataset] = []
    for name in sorted({pair.dataset or "" for pair in pairs} | set(aside)):
        own_pairs = [pair for pair in pairs if (pair.dataset or "") == name]
        own = [issue for issue in issues if (issue.dataset or "") == name]
        verdicts: Counter[MergedVerdict] = Counter(issue.verdict for issue in own)
        counted = sum(pair.counted for pair in own_pairs)
        status = _dataset_status(counted, verdicts)
        rows.append(
            SummaryDataset(
                dataset=name or None,
                status="incomplete" if aside[name] and status in _NO_FIX else status,
                pairs=len(own_pairs),
                counted_pairs=counted,
                set_aside=aside[name],
                issues=len(own),
                present_now=sum(issue.now == "present" for issue in own),
                true_leak=verdicts["true_leak"],
                true_leak_present_now=sum(
                    issue.verdict == "true_leak" and issue.now == "present" for issue in own
                ),
                not_a_leak=verdicts["not_a_leak"],
                unknown=verdicts["unknown"],
                conflict=verdicts["conflict"],
            )
        )
    return tuple(rows)


def _uncounted(
    pairs: Sequence[SummaryPair], groups: dict[str, _Group], imports: Sequence[SummaryImport]
) -> SummaryUncounted:
    # Human records count as left out when their pair is not counted or their file is set aside.
    counted = {pair.ref for pair in pairs if pair.counted}
    skipped = [
        (ref, item)
        for ref, group in groups.items()
        for member in group
        if ref not in counted or member.check != "rebuilt"
        for item in member.case.findings
    ]
    findings = {(ref, item.key) for ref, item in skipped if ref not in counted}
    verdicts = {(ref, item.key) for ref, item in skipped if item.verdict != "unknown"}
    causes = {(ref, item.key) for ref, item in skipped if item.cause != "unknown"}
    return SummaryUncounted(
        pairs=len(pairs) - len(counted),
        case_files=sum(row.check != "rebuilt" for row in imports),
        findings=len(findings),
        verdicts_recorded=len(verdicts),
        causes_recorded=len(causes),
    )


def _label_conflicts(inputs: Iterable[SummaryInput]) -> list[Entry]:
    seen: dict[tuple[str, str], set[str]] = defaultdict(set)
    for item in _usable(inputs):
        for revision in (item.case.before, item.case.after):
            if revision.label is not None:
                seen[item.case.dataset or "", revision.label].add(revision_id(revision))
    return [(name or None, label) for (name, label), ids in sorted(seen.items()) if len(ids) > 1]


def summarize(
    inputs: Sequence[SummaryInput], tool: SummaryTool, invalid: Sequence[SummaryInvalid] = ()
) -> SummaryRecord:
    """Merge imported cases; the same inputs in any order give the same record.

    ``invalid`` lists case files that could be read but are not valid cases; like every case
    whose receipts do not rebuild it, they are listed and set aside, never counted.
    """
    if not inputs and not invalid:
        message = "A summary needs at least one recheck case"
        raise ValidationError(message)
    groups = _groups(inputs)
    imports = _imports(groups)
    pairs = _with_latest([_pair(ref, members, imports[ref]) for ref, members in groups.items()])
    latest = {pair.ref for pair in pairs if pair.latest}
    issues = _issues(_observed(pairs, groups, imports), latest)
    paired = tuple(row for group in imports.values() for row in group)
    rows = (*paired, *_invalid(invalid, len(paired) + 1))
    scopes = Counter(pair.scope for pair in pairs if pair.counted and pair.scope is not None)
    return SummaryRecord(
        tool=tool,
        imports=rows,
        pairs=pairs,
        scopes=dict(sorted(scopes.items())),
        datasets=_datasets(pairs, issues, rows),
        issues=issues,
        measured=measured(issues),
        recorded=recorded(pairs, issues),
        uncounted=_uncounted(pairs, groups, rows),
        open_items=open_items(rows, pairs, issues, _label_conflicts(inputs)),
    )
