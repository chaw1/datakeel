# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Replay frozen routing policies on held-out labeled families and recorded batch costs."""

from bisect import bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from itertools import pairwise
from typing import Literal

from datakeel.core.errors import ValidationError
from datakeel.core.routing_calibration_models import (
    NONE,
    CalibrationObservation,
    CascadeDecision,
    ConformalTable,
    EscalationPolicy,
    EvaluationReport,
    IsotonicTable,
    RoutingContext,
    TierReplay,
)
from datakeel.harness.routing_calibration import calibrated_error, route_isotonic
from datakeel.harness.routing_calibration_artifacts import is_current
from datakeel.harness.routing_conformal import route_conformal

_DEFAULT_EDGES = tuple(i / 10 for i in range(11))


@dataclass(frozen=True)
class _Result:
    observation: CalibrationObservation
    decision: CascadeDecision
    error_probability: float | None


def _holdout(
    observations: Sequence[CalibrationObservation], excluded: Iterable[str]
) -> RoutingContext:
    if not observations:
        msg = "Evaluation requires at least one held-out observation"
        raise ValidationError(msg)
    if not set(excluded).isdisjoint(item.family for item in observations):
        msg = "Evaluation families must be disjoint from calibration and threshold tuning"
        raise ValidationError(msg)
    context = observations[0].replay.context
    if any(item.replay.context != context for item in observations):
        msg = "Evaluate one frozen replay context at a time"
        raise ValidationError(msg)
    return context


def _reliability(
    rows: Sequence[_Result], edges: tuple[float, ...]
) -> tuple[tuple[int, ...], float | None, float | None]:
    if not edges or edges[0] != 0 or edges[-1] != 1 or not all(a < b for a, b in pairwise(edges)):
        msg = "ECE bin edges must strictly increase from 0 to 1"
        raise ValidationError(msg)
    counts = [0] * (len(edges) - 1)
    residuals = [0.0] * len(counts)
    squared_error = 0.0
    for row in rows:
        probability = row.error_probability
        if probability is None:
            continue
        index = min(bisect_right(edges, probability) - 1, len(counts) - 1)
        error = row.observation.replay.tiers[0].prediction != row.observation.truth
        counts[index] += 1
        residuals[index] += probability - int(error)
        squared_error += (probability - int(error)) ** 2
    n = sum(counts)
    if not n:
        return tuple(counts), None, None
    return tuple(counts), squared_error / n, sum(map(abs, residuals)) / n


def _total(values: Iterable[float | None]) -> float | None:
    total = 0.0
    for value in values:
        if value is None:
            return None
        total += value
    return total


def _usage(rows: Sequence[_Result]) -> tuple[float | None, float | None]:
    paths = [row.observation.replay.tiers[: row.decision.reached] for row in rows]
    tokens = _total(tier.tokens for path in paths for tier in path)
    latencies = [_total(tier.latency_ms for tier in path) for path in paths]
    measured = sorted(ms for ms in latencies if ms is not None)
    # Nearest-rank p95; unknown reached-batch meters leave the aggregate unknown.
    p95 = measured[len(rows) - len(rows) // 20 - 1] if len(measured) == len(rows) else None
    return tokens / len(rows) if tokens is not None else None, p95


def _strong_cost(
    tiers: Sequence[TierReplay],
) -> tuple[Decimal, Literal["recorded_point", "recorded_batch"]]:
    point_costs = [tier.point_cost for tier in tiers if tier.point_cost is not None]
    if len(point_costs) == len(tiers):
        return sum(point_costs, start=Decimal(0)) / len(tiers), "recorded_point"
    if point_costs:
        msg = "Strong-tier point costs must be recorded for every evaluation case or none"
        raise ValidationError(msg)
    return sum((tier.cost for tier in tiers), start=Decimal(0)) / len(tiers), "recorded_batch"


def _report(
    rows: Sequence[_Result], edges: tuple[float, ...], joint_bound: Decimal | None
) -> EvaluationReport:
    n = len(rows)
    accepted = [row for row in rows if row.decision.accepted]
    errors = sum(row.decision.label != row.observation.truth for row in accepted)
    strong = [row.observation.replay.tiers[-1] for row in rows]
    baseline_cost, baseline_basis = _strong_cost(strong)
    strong_accepted = sum(tier.prediction != NONE for tier in strong)
    strong_errors = sum(
        tier.prediction not in (NONE, row.observation.truth)
        for tier, row in zip(strong, rows, strict=True)
    )
    counts, brier, ece = _reliability(rows, edges)
    mean_tokens, p95 = _usage(rows)
    return EvaluationReport(
        samples=n,
        accepted=len(accepted),
        accepted_errors=errors,
        accepted_coverage=len(accepted) / n,
        abstention_rate=(n - len(accepted)) / n,
        selective_error=errors / len(accepted) if accepted else None,
        joint_accepted_error_rate=errors / n,
        joint_error_bound=joint_bound,
        calibration_count=sum(counts),
        bin_edges=edges,
        bin_counts=counts,
        ece=ece,
        brier_score=brier,
        tier_calls=tuple(
            sum(row.decision.reached > i for row in rows)
            for i in range(len(rows[0].observation.replay.tiers))
        ),
        expected_cost=sum((row.decision.cost for row in rows), start=Decimal(0)) / n,
        always_strong_cost=baseline_cost,
        always_strong_basis=baseline_basis,
        strong_accepted_coverage=strong_accepted / n,
        strong_selective_error=strong_errors / strong_accepted if strong_accepted else None,
        mean_tokens=mean_tokens,
        p95_latency_ms=p95,
    )


def evaluate_conformal(
    table: ConformalTable | None,
    observations: Sequence[CalibrationObservation],
    *,
    as_of: datetime,
    error_table: IsotonicTable | None = None,
    bin_edges: tuple[float, ...] = _DEFAULT_EDGES,
) -> EvaluationReport:
    """Score singleton decisions; an optional independent PAVA forecast scores cheap errors."""
    families = table.families if table else ()
    context = _holdout(observations, (*families, *(error_table.families if error_table else ())))
    bound = None
    if table is not None and table.context == context and is_current(table.expires_at, as_of):
        bound = table.joint_error_bound
    rows = [
        _Result(
            observation,
            route_conformal(table, observation.replay, as_of=as_of),
            calibrated_error(error_table, observation.replay, as_of=as_of),
        )
        for observation in observations
    ]
    return _report(rows, bin_edges, bound)


def evaluate_isotonic(
    policy: EscalationPolicy | None,
    observations: Sequence[CalibrationObservation],
    *,
    as_of: datetime,
    bin_edges: tuple[float, ...] = _DEFAULT_EDGES,
) -> EvaluationReport:
    """Score a fixed paired-model escalation policy on unseen families."""
    _holdout(observations, (*policy.table.families, *policy.families) if policy else ())
    rows = [
        _Result(
            observation,
            route_isotonic(policy, observation.replay, as_of=as_of),
            calibrated_error(policy.table if policy else None, observation.replay, as_of=as_of),
        )
        for observation in observations
    ]
    return _report(rows, bin_edges, None)
