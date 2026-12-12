# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Reproducible, leakage-aware region mining with a separate review-only evaluation."""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from datakeel.core.errors import ValidationError
from datakeel.core.hard_example_models import (
    HardExampleEvaluation,
    HardExampleExclusion,
    HardExampleMetrics,
    HardExamplePick,
    HardExampleRanking,
    HardExampleReport,
    HardExampleRequest,
    HardExampleReviews,
    HardExampleSelection,
)
from datakeel.core.vector_models import vector_hash

if TYPE_CHECKING:
    from datakeel.core.hard_example_models import (
        HardExampleReview,
        HardExampleRow,
        HardExampleStrategy,
    )

_MAX_PAIRS = 250_000
_MAX_PRODUCTS = 134_217_728


def _keys(row: HardExampleRow) -> tuple[str, ...]:
    return row.sample_id, row.content_revision, row.source_group, row.duplicate_group


def _components(rows: tuple[HardExampleRow, ...]) -> dict[str, str]:
    """Expand each identity bucket once, including transitive links through other regions."""
    members: dict[tuple[int, str], list[HardExampleRow]] = defaultdict(list)
    for row in rows:
        for key in enumerate(_keys(row)):
            members[key].append(row)
    groups: dict[str, str] = {}
    for root in rows:
        if root.region_id in groups:
            continue
        groups[root.region_id] = root.region_id
        pending = [root]
        while pending:
            for key in enumerate(_keys(pending.pop())):
                for item in members.pop(key, []):
                    if item.region_id not in groups:
                        groups[item.region_id] = root.region_id
                        pending.append(item)
    return groups


def _exclusions(
    rows: tuple[HardExampleRow, ...], groups: dict[str, str], seeds: set[str]
) -> tuple[HardExampleExclusion, ...]:
    seed_groups = {groups[seed] for seed in seeds}
    protected = {groups[row.region_id] for row in rows if row.split != "train"}
    if seed_groups & protected:
        msg = "hard_example_seed_leakage"
        raise ValidationError(msg)
    removed: list[HardExampleExclusion] = []
    for row in rows:
        if row.region_id in seeds:
            reason = "seed"
        elif row.split != "train":
            reason = "held_out"
        elif groups[row.region_id] in seed_groups:
            reason = "seed_group"
        elif groups[row.region_id] in protected:
            reason = "held_out_group"
        else:
            continue
        removed.append(HardExampleExclusion(region_id=row.region_id, reason=reason))
    return tuple(removed)


def _check_capacity(count: int, seeds: int, limit: int, width: int) -> None:
    # Each round removes at least one region. Update its similarities once, without a matrix.
    pairs = count * seeds + sum(count - rank for rank in range(1, limit))
    if pairs > _MAX_PAIRS or pairs * width > _MAX_PRODUCTS:
        msg = "hard_example_comparison_limit"
        raise ValidationError(msg)


@dataclass(frozen=True)
class _Embedding:
    row: HardExampleRow
    norm: float

    def cosine(self, other: _Embedding) -> float:
        coordinates = zip(self.row.vector, other.row.vector, strict=True)
        dot = math.fsum(a * b for a, b in coordinates)
        score = dot / (self.norm * other.norm)
        # Avoid a second pass for ordinary pairs. Closeness alone never creates a tie.
        if abs(score) < 1.0 and math.isclose(abs(score), 1.0) and self._parallel(other):
            return math.copysign(1.0, dot)
        return max(-1.0, min(1.0, score))

    def _parallel(self, other: _Embedding) -> bool:
        # Products of two finite float32 coordinates are exact in float64.
        left, right = self.row.vector, other.row.vector
        pivot = next(i for i, value in enumerate(left) if value)
        return all(a * right[pivot] == b * left[pivot] for a, b in zip(left, right, strict=True))


@dataclass(frozen=True)
class _Candidate:
    embedding: _Embedding
    group: str
    seed: str
    similarity: float

    @property
    def region_id(self) -> str:
        return self.embedding.row.region_id

    def pick(self, rank: int, score: float, redundancy: float | None = None) -> HardExamplePick:
        row = self.embedding.row
        return HardExamplePick(
            region_id=row.region_id,
            sample_id=row.sample_id,
            content_revision=row.content_revision,
            rank=rank,
            nearest_seed_id=self.seed,
            similarity=self.similarity,
            risk_score=row.risk_score,
            score=score,
            redundancy=redundancy,
        )


def _candidates(
    rows: tuple[HardExampleRow, ...],
    groups: dict[str, str],
    seeds: set[str],
    eligible: set[str],
) -> list[_Candidate]:
    embeddings = {
        row.region_id: _Embedding(row, math.sqrt(math.fsum(x * x for x in row.vector)))
        for row in rows
        if row.region_id in seeds or row.region_id in eligible
    }
    candidates: list[_Candidate] = []
    for region_id, point in embeddings.items():
        if region_id in eligible:
            distance, nearest = min((-point.cosine(embeddings[s]), s) for s in seeds)
            candidates.append(_Candidate(point, groups[region_id], nearest, -distance))
    return candidates


def _draw(seed: int, namespace: str, identity: str) -> float:
    # The top 52 bits fit exactly in a double. Each independent group gets one draw.
    return int(vector_hash([seed, namespace, identity])[:13], 16) / 2**52


def _baseline(
    candidates: list[_Candidate], limit: int, strategy: HardExampleStrategy, seed: int
) -> HardExampleRanking:
    def key(item: _Candidate) -> tuple[float, float, str]:
        if strategy == "random":
            return (
                -_draw(seed, "group", item.group),
                -_draw(seed, "crop", item.region_id),
                item.region_id,
            )
        score = item.similarity if strategy == "similarity" else item.embedding.row.risk_score
        return -score, 0.0, item.region_id

    included: dict[str, HardExamplePick] = {}
    for item in sorted(candidates, key=key):
        if item.group not in included:
            included[item.group] = item.pick(len(included) + 1, -key(item)[0])
            if len(included) == limit:
                break
    return HardExampleRanking(strategy=strategy, picks=tuple(included.values()))


def _diverse(candidates: list[_Candidate], limit: int, weight: float) -> HardExampleRanking:
    """Choose the nearest first, then penalize the strongest positive overlap so far."""
    remaining = candidates
    redundancy: dict[str, float] = {}
    picks: list[HardExamplePick] = []

    def order(item: _Candidate) -> tuple[float, str]:
        score = item.similarity
        if picks:
            score = (1 - weight) * score - weight * redundancy[item.region_id]
        return -score, item.region_id

    for rank in range(1, limit + 1):
        best = min(remaining, key=order)
        picks.append(best.pick(rank, -order(best)[0], redundancy.get(best.region_id)))
        if rank == limit:
            break
        remaining = [item for item in remaining if item.group != best.group]
        for item in remaining:
            overlap = item.embedding.cosine(best.embedding)
            redundancy[item.region_id] = max(redundancy.get(item.region_id, 0.0), overlap)
    return HardExampleRanking(strategy="diverse", picks=tuple(picks))


def select_hard_examples(request: HardExampleRequest) -> HardExampleReport:
    """Freeze four equal-budget, one-region-per-component strategies before opening reviews."""
    request = HardExampleRequest.model_validate(request)
    rows = tuple(sorted(request.rows, key=lambda row: row.region_id))
    seeds = set(request.confirmed_seed_ids)
    groups = _components(rows)
    excluded = _exclusions(rows, groups, seeds)
    eligible = set(groups).difference(item.region_id for item in excluded)
    group_count = len({groups[item] for item in eligible})
    limit = min(group_count, request.budget)
    _check_capacity(len(eligible), len(seeds), limit, len(rows[0].vector))
    candidates = _candidates(rows, groups, seeds, eligible)
    selection = HardExampleSelection(
        dataset_id=request.dataset_id,
        version_id=request.version_id,
        encoder_digest=request.encoder_digest,
        request_digest=request.digest(),
        confirmed_seed_ids=tuple(sorted(seeds)),
        budget=request.budget,
        random_seed=request.random_seed,
        diversity_weight=request.diversity_weight,
        eligible_regions=len(eligible),
        eligible_groups=group_count,
        shortfall=request.budget - limit,
        exclusions=excluded,
        strategies=(
            _baseline(candidates, limit, "random", request.random_seed),
            _baseline(candidates, limit, "risk", request.random_seed),
            _baseline(candidates, limit, "similarity", request.random_seed),
            _diverse(candidates, limit, request.diversity_weight),
        ),
    )
    return HardExampleReport.seal(selection)


def _metrics(
    ranking: HardExampleRanking, reviews: dict[str, HardExampleReview]
) -> HardExampleMetrics:
    observations = [reviews[pick.region_id] for pick in ranking.picks]
    confirmed = [item.error_id for item in observations if item.error_id is not None]
    count = len(set(confirmed))
    duration = sum(item.review_ms for item in observations)
    cost = sum(item.cost_nanos for item in observations)
    return HardExampleMetrics(
        strategy=ranking.strategy,
        reviewed=len(observations),
        confirmed_errors=len(confirmed),
        independent_errors=count,
        review_ms=duration,
        cost_nanos=cost,
        errors_per_hour=count * 3_600_000 / duration if duration else None,
        cost_per_error_nanos=cost / count if count else None,
    )


def evaluate_hard_examples(
    report: HardExampleReport, reviews: HardExampleReviews
) -> HardExampleEvaluation:
    """Compare confirmed review yield only on the exact union of the four frozen queues."""
    report = HardExampleReport.model_validate(report.model_dump())
    reviews = HardExampleReviews.model_validate(reviews)
    if reviews.selection_digest != report.selection_digest:
        msg = "hard_example_wrong_selection"
        raise ValidationError(msg)
    selected = {
        pick.region_id: pick.content_revision for run in report.strategies for pick in run.picks
    }
    if selected != {row.region_id: row.content_revision for row in reviews.rows}:
        msg = "hard_example_review_mismatch"
        raise ValidationError(msg)
    observed = {row.region_id: row for row in reviews.rows}
    canonical = reviews.model_copy(
        update={"rows": tuple(observed[key] for key in sorted(observed))}
    )
    return HardExampleEvaluation(
        selection_digest=report.selection_digest,
        reviews_digest=vector_hash(canonical.model_dump(mode="json")),
        strategies=tuple(_metrics(run, observed) for run in report.strategies),
    )
