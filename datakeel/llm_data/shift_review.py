# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Select explicitly shareable references from empirically changed document categories."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from datakeel.core.corpus_shift_report import ShiftReview
from datakeel.quality.corpus_shift import is_minority

if TYPE_CHECKING:
    from collections.abc import Iterator

    from datakeel.core.corpus_shift_metrics import ShiftPopulation, ShiftScan, ShiftWitness

type _Scope = Literal["global", "source", "source_language_task"]
type _ScopeKey = tuple[str, ...]
type _Side = Literal["reference", "candidate"]
type _Reason = Literal["disappeared_minority", "disappeared", "introduced", "distribution_change"]


@dataclass(frozen=True)
class _Shares:
    counts: dict[str, int]
    total: int

    @classmethod
    def from_population(cls, population: ShiftPopulation) -> _Shares:
        counts = {cell.category: cell.documents for cell in population.cells}
        return cls(counts, sum(counts.values()))


def _scopes(scan: ShiftScan) -> dict[_ScopeKey, _Shares]:
    scopes: dict[_ScopeKey, _Shares] = {(): _Shares.from_population(scan.global_population)}
    for group in scan.groups:
        key = (
            (group.source, group.language, group.task)
            if group.language is not None and group.task is not None
            else (group.source,)
        )
        scopes[key] = _Shares.from_population(group.population)
    return scopes


@dataclass(frozen=True)
class _Change:
    side: _Side
    reason: _Reason
    priority: int
    magnitude: float


def _change(left: _Shares, right: _Shares, category: str) -> _Change | None:
    if not left.total or not right.total:
        return None
    before = left.counts.get(category, 0)
    after = right.counts.get(category, 0)
    delta = after * left.total - before * right.total
    magnitude = abs(delta) / (left.total * right.total)
    if not delta:
        return None
    if not after:
        if is_minority(before, left.total):
            return _Change("reference", "disappeared_minority", 0, magnitude)
        return _Change("reference", "disappeared", 1, magnitude)
    if not before:
        return _Change("candidate", "introduced", 2, magnitude)
    return _Change("candidate" if delta > 0 else "reference", "distribution_change", 3, magnitude)


type _Rank = tuple[int, float, str, str, str, str]


@dataclass(frozen=True)
class _Suggestion:
    rank: _Rank
    bucket: tuple[_Side, _ScopeKey, str]
    review: ShiftReview


def _ranked(
    witness: ShiftWitness,
    side: _Side,
    left: dict[_ScopeKey, _Shares],
    right: dict[_ScopeKey, _Shares],
) -> Iterator[_Suggestion]:
    scope_keys: tuple[tuple[_Scope, _ScopeKey], ...] = (
        ("global", ()),
        ("source", (witness.source,)),
        ("source_language_task", (witness.source, witness.language, witness.task)),
    )
    for scope, key in scope_keys:
        if key not in left or key not in right:
            continue
        change = _change(left[key], right[key], witness.category)
        if change and change.side == side:
            review = ShiftReview(
                **witness.model_dump(), side=side, scope=scope, reason=change.reason
            )
            rank = (
                change.priority,
                -change.magnitude,
                scope,
                witness.category,
                witness.source,
                witness.review_ref,
            )
            yield _Suggestion(rank, (side, key, witness.category), review)


def select_witnesses(
    reference: ShiftScan, candidate: ShiftScan, limit: int
) -> tuple[ShiftReview, ...]:
    """Choose each handle's strongest change and keep at most one handle per selected bucket."""
    if not limit:
        return ()
    left, right = _scopes(reference), _scopes(candidate)
    best: dict[tuple[_Side, _ScopeKey, str], _Suggestion] = {}
    sides: tuple[tuple[_Side, ShiftScan], ...] = (
        ("reference", reference),
        ("candidate", candidate),
    )
    for side, scan in sides:
        for witness in scan.witnesses:
            suggestion = min(
                _ranked(witness, side, left, right), key=lambda s: s.rank, default=None
            )
            if suggestion is None:
                continue
            previous = best.get(suggestion.bucket)
            if previous is None or suggestion.rank < previous.rank:
                best[suggestion.bucket] = suggestion
                if len(best) > limit:
                    del best[max(best, key=lambda key: best[key].rank)]
    return tuple(item.review for item in sorted(best.values(), key=lambda s: s.rank))
