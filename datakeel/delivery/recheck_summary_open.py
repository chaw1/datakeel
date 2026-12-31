# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Rank the unfinished work in a recheck summary; the first item is what to do next round.

Set-aside case files come first, then contradicting records, then pairs without a conclusion,
then missing human records. Within one kind, the dataset with more open references comes first.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence

from datakeel.delivery.recheck_summary_models import (
    OPEN_ORDER,
    SET_ASIDE,
    OpenKind,
    SummaryImport,
    SummaryIssue,
    SummaryOpenItem,
    SummaryPair,
)

type Entry = tuple[str | None, str]


def _items(kind: OpenKind, entries: Iterable[Entry]) -> list[SummaryOpenItem]:
    grouped: dict[str, dict[str, None]] = defaultdict(dict)
    for dataset, ref in entries:
        grouped[dataset or ""][ref] = None
    return [
        SummaryOpenItem(kind=kind, dataset=name or None, count=len(refs), refs=tuple(refs))
        for name, refs in grouped.items()
    ]


def _rank(item: SummaryOpenItem) -> tuple[int, int, str]:
    return OPEN_ORDER.index(item.kind), -item.count, item.dataset or ""


def _reviews(pairs: Sequence[SummaryPair], value: str) -> list[Entry]:
    return [
        (pair.dataset, pair.ref)
        for pair in pairs
        if pair.counted and value in (pair.coverage_before, pair.coverage_after, pair.fix_note)
    ]


def _causes(issues: Sequence[SummaryIssue], cause: str) -> list[Entry]:
    return [
        (issue.dataset, issue.key)
        for issue in issues
        for observation in issue.observations
        if observation.status == "no_longer_present" and observation.cause == cause
    ]


def _verdicts(issues: Sequence[SummaryIssue], verdict: str) -> list[Entry]:
    # Issues still present in a latest revision come first.
    ordered = sorted(issues, key=lambda issue: issue.now != "present")
    return [(issue.dataset, issue.key) for issue in ordered if issue.verdict == verdict]


def open_items(
    imports: Sequence[SummaryImport],
    pairs: Sequence[SummaryPair],
    issues: Sequence[SummaryIssue],
    labels: Sequence[Entry],
) -> tuple[SummaryOpenItem, ...]:
    """List unfinished work per kind and dataset, each pointing back to its references."""
    # A pair whose every file is set aside is fixed through those files, not as a pair.
    judged = [pair for pair in pairs if "case_set_aside" not in pair.reasons]
    entries: dict[OpenKind, Sequence[Entry]] = {
        "verdict_conflict": _verdicts(issues, "conflict"),
        "cause_conflict": _causes(issues, "conflict"),
        "review_conflict": _reviews(pairs, "conflict"),
        "results_differ": [
            (pair.dataset, pair.ref) for pair in pairs if "results_differ" in pair.reasons
        ],
        "label_conflict": labels,
        "dataset_unnamed": [(None, pair.ref) for pair in judged if pair.dataset is None],
        "not_comparable": [(pair.dataset, pair.ref) for pair in judged if not pair.comparable],
        "unreviewed": _verdicts(issues, "unknown"),
        "cause_unknown": _causes(issues, "unknown"),
        "review_unknown": _reviews(pairs, "unknown"),
    }
    for kind in SET_ASIDE:
        entries[kind] = [(row.dataset, row.ref) for row in imports if row.check == kind]
    items = [item for kind in OPEN_ORDER for item in _items(kind, entries[kind])]
    return tuple(sorted(items, key=_rank))
