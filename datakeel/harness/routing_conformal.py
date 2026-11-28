# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Calibrate frequency prediction sets and replay a singleton-only routing cascade."""

from __future__ import annotations

from collections import Counter
from decimal import MAX_EMAX, MIN_EMIN, ROUND_DOWN, Context, Decimal
from math import inf
from typing import TYPE_CHECKING

from datakeel.core.routing_calibration_models import (
    NONE,
    CascadeDecision,
    ConformalTable,
    TierThreshold,
    conformal_rank,
)
from datakeel.harness.routing_calibration_artifacts import is_current

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

    from datakeel.core.routing_calibration_models import CalibrationObservation, ReplayInput


def finite_sample_quantile(scores: Sequence[float], alpha: Decimal) -> float:
    """Take the one-based split-conformal order statistic, augmented with positive infinity."""
    if any(not 0 <= score <= 1 for score in scores):
        msg = "Nonconformity scores must be finite probabilities"
        raise ValueError(msg)
    rank = conformal_rank(len(scores), alpha)
    return inf if rank > len(scores) else sorted(scores)[rank - 1]


def _tier_budget(alpha: Decimal, tiers: int) -> Decimal:
    if not alpha.is_finite() or not 0 < alpha < 1:
        msg = "The total error budget must be strictly between zero and one"
        raise ValueError(msg)
    # For a recurring decimal (e.g. 0.1 / 3), keep the finite budget on the safe side.
    division = Context(
        prec=max(28, len(alpha.as_tuple().digits)),
        rounding=ROUND_DOWN,
        Emin=MIN_EMIN,
        Emax=MAX_EMAX,
    )
    return division.divide(alpha, Decimal(tiers))


def _frequency_score(count: int, draws: int) -> float:
    # Compute (1 - empirical frequency) with a single rounding, identical at fit and replay.
    return (draws - count) / draws


def _fit_tier(
    observations: Sequence[CalibrationObservation], index: int, alpha: Decimal
) -> TierThreshold:
    scores: list[float] = []
    for observation in observations:
        draws = observation.replay.tiers[index].samples
        scores.append(_frequency_score(draws.count(observation.truth), len(draws)))
    cutoff = finite_sample_quantile(scores, alpha)
    return TierThreshold(
        alpha=alpha,
        n=len(scores),
        rank=conformal_rank(len(scores), alpha),
        cutoff=None if cutoff == inf else cutoff,
    )


def fit_conformal(
    observations: Sequence[CalibrationObservation], *, alpha: Decimal, expires_at: datetime
) -> ConformalTable:
    """Fit every tier on the full calibration split with one independent unit per family."""
    if not observations:
        msg = "A nonempty calibration split is required"
        raise ValueError(msg)
    context = observations[0].replay.context
    if any(row.replay.context != context for row in observations):
        msg = "All calibration observations must share the same routing context"
        raise ValueError(msg)
    families = tuple(sorted(row.family for row in observations))
    if len(set(families)) != len(families):
        msg = "Conformal calibration requires one observation per independent family"
        raise ValueError(msg)
    tier_alpha = _tier_budget(alpha, len(context.tiers))
    return ConformalTable(
        context=context,
        expires_at=expires_at,
        families=families,
        thresholds=tuple(_fit_tier(observations, i, tier_alpha) for i in range(len(context.tiers))),
    )


def _prediction_set(
    vocabulary: tuple[str, ...], samples: tuple[str, ...], cutoff: float | None
) -> tuple[str, ...]:
    if cutoff is None:
        return vocabulary
    counts = Counter(samples)
    return tuple(
        label for label in vocabulary if _frequency_score(counts[label], len(samples)) <= cutoff
    )


def _unavailable(replay: ReplayInput, reason: str) -> CascadeDecision:
    # The offline entry point receives the first batch after its calls have settled.
    return CascadeDecision(
        label=NONE, accepted=False, reached=1, cost=replay.tiers[0].cost, reason=reason
    )


def route_conformal(
    table: ConformalTable | None, replay: ReplayInput, *, as_of: datetime
) -> CascadeDecision:
    """Replay paid batches until a finite-threshold singleton or final clarification."""
    if table is None:
        return _unavailable(replay, "missing_table")
    if table.context != replay.context:
        return _unavailable(replay, "context_mismatch")
    if not is_current(table.expires_at, as_of):
        return _unavailable(replay, "expired_table")

    sets: list[tuple[str, ...]] = []
    cost = Decimal(0)
    label = NONE
    reason = "exhausted"
    for tier, threshold in zip(replay.tiers, table.thresholds, strict=True):
        cost += tier.cost
        candidates = _prediction_set(table.context.vocabulary, tier.samples, threshold.cutoff)
        sets.append(candidates)
        if threshold.cutoff is not None and len(candidates) == 1:
            label = candidates[0]
            reason = "singleton_none" if label == NONE else "singleton"
            break
    return CascadeDecision(
        label=label,
        accepted=label != NONE,
        reached=len(sets),
        cost=cost,
        reason=reason,
        prediction_sets=tuple(sets),
    )
