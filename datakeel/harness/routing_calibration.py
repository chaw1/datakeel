# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Offline isotonic error calibration and paired two-tier escalation replay."""

from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from itertools import groupby
from math import exp, fsum
from operator import itemgetter

from datakeel.core.errors import ValidationError
from datakeel.core.routing_calibration_models import (
    NONE,
    PAIRED_TIERS,
    CalibrationObservation,
    CascadeDecision,
    EscalationPolicy,
    FeatureSignal,
    IsotonicTable,
    ReplayInput,
    TopTwoSignal,
)
from datakeel.harness.routing_calibration_artifacts import is_current


def uncertainty_score(signal: TopTwoSignal | FeatureSignal) -> float:
    """Return one minus the mean greedy probability margin, or the marked feature score."""
    if isinstance(signal, FeatureSignal):
        return signal.score
    margins = (exp(first) - exp(second) for first, second in signal.logprobs)
    return 1.0 - fsum(margins) / len(signal.logprobs)


@dataclass
class _Block:
    """Keep exact integer weights while pooling one flat piece of the curve."""

    upper: float
    count: int
    errors: int


def pava(points: Sequence[tuple[float, int]]) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """Fit nondecreasing binary error rates, weighting repeated scores by multiplicity."""
    if not points:
        msg = "isotonic calibration needs labeled observations"
        raise ValidationError(msg)
    for score, error in points:
        if not 0 <= score <= 1 or error not in (0, 1):
            msg = "PAVA needs scores in [0,1] and binary error indicators"
            raise ValidationError(msg)
    blocks: list[_Block] = []
    for score, group in groupby(sorted(points, key=itemgetter(0)), key=itemgetter(0)):
        block = _Block(score, 0, 0)
        for _, error in group:
            block.count += 1
            block.errors += error
        while blocks and blocks[-1].errors * block.count >= block.errors * blocks[-1].count:
            previous = blocks.pop()
            block.count += previous.count
            block.errors += previous.errors
        blocks.append(block)
    return tuple(b.upper for b in blocks), tuple(b.errors / b.count for b in blocks)


def fit_isotonic(
    observations: Sequence[CalibrationObservation], *, expires_at: datetime
) -> IsotonicTable:
    """Fit the first tier's error probability under one frozen contract and score mode."""
    if not observations:
        msg = "isotonic calibration needs labeled observations"
        raise ValidationError(msg)
    reference = observations[0].replay
    source = reference.tiers[0].signal
    if source is None:
        msg = "missing uncertainty signal in isotonic calibration"
        raise ValidationError(msg)
    points: list[tuple[float, bool]] = []
    for observation in observations:
        replay = observation.replay
        tier = replay.tiers[0]
        signal = tier.signal
        if replay.context != reference.context or signal is None or signal.mode != source.mode:
            msg = "all calibration observations must share a routing context and score mode"
            raise ValidationError(msg)
        points.append((uncertainty_score(signal), observation.truth != tier.prediction))
    endpoints, rates = pava(points)
    return IsotonicTable(
        context=reference.context,
        mode=source.mode,
        endpoints=endpoints,
        rates=rates,
        expires_at=expires_at,
        families=tuple(sorted({observation.family for observation in observations})),
    )


def calibrated_error(
    table: IsotonicTable | None, replay: ReplayInput, *, as_of: datetime
) -> float | None:
    """Look up the first block ending at or above the score; saturate beyond both ends."""
    if table is None or replay.context != table.context or not is_current(table.expires_at, as_of):
        return None
    signal = replay.tiers[0].signal
    if signal is None or signal.mode != table.mode:
        return None
    index = bisect_left(table.endpoints, uncertainty_score(signal))
    return table.rates[min(index, len(table.rates) - 1)]


def _paired_deltas(
    table: IsotonicTable, observations: Sequence[CalibrationObservation], as_of: datetime
) -> list[tuple[float, Decimal, int]]:
    """Measure cost saved and change in mistakes when keeping each cheap prediction."""
    deltas: list[tuple[float, Decimal, int]] = []
    for observation in observations:
        replay = observation.replay
        probability = calibrated_error(table, replay, as_of=as_of)
        if probability is None:
            msg = "paired observations need a current matching table and uncertainty signal"
            raise ValidationError(msg)
        cheap, strong = replay.tiers
        cheap_error = int(cheap.prediction != observation.truth)
        delta = cheap_error - int(strong.prediction != observation.truth)
        deltas.append((probability, strong.cost, delta))
    return sorted(deltas, key=itemgetter(0))


def tune_escalation(
    table: IsotonicTable,
    observations: Sequence[CalibrationObservation],
    *,
    as_of: datetime,
    error_penalty: Decimal,
) -> EscalationPolicy:
    """Minimize observed cost + penalty per wrong label across tied threshold groups.

    Starting with all requests escalated, keeping a cheap reply saves its paired strong cost
    and changes the mistake count by its paired difference. The always-paid cheap cost is
    constant across the sweep. Prefer fewer errors, then fewer escalations on a loss tie.
    """
    if not observations or len(table.context.tiers) != PAIRED_TIERS:
        msg = "threshold selection requires held-out paired observations and two tiers"
        raise ValidationError(msg)
    families = tuple(sorted({observation.family for observation in observations}))
    if set(families).intersection(table.families):
        msg = "threshold selection families overlap the calibration families"
        raise ValidationError(msg)
    if not error_penalty.is_finite() or error_penalty < 0:
        msg = "error_penalty must be a finite nonnegative cost per wrong label"
        raise ValidationError(msg)
    deltas = _paired_deltas(table, observations, as_of)
    saved = Decimal(0)
    errors = kept = 0
    best = (Decimal(0), 0, 0)
    cutoff: float | None = None
    for probability, group in groupby(deltas, key=itemgetter(0)):
        for _, strong_cost, error_delta in group:
            saved += strong_cost
            errors += error_delta
            kept += 1
        loss = (error_penalty * errors - saved, errors, -kept)
        if loss < best:
            best, cutoff = loss, probability
    return EscalationPolicy(table=table, families=families, max_accepted_error=cutoff)


def route_isotonic(
    policy: EscalationPolicy | None, replay: ReplayInput, *, as_of: datetime
) -> CascadeDecision:
    """Replay a tuned policy, charging each reached tier including on clarification."""
    cheap = replay.tiers[0]
    probability = calibrated_error(policy.table if policy else None, replay, as_of=as_of)
    if policy is None or probability is None or len(replay.tiers) != PAIRED_TIERS:
        return CascadeDecision(
            label=NONE, accepted=False, reached=1, cost=cheap.cost, reason="uncalibrated"
        )
    cutoff = policy.max_accepted_error
    if cutoff is None or probability > cutoff:
        strong = replay.tiers[1]
        label, cost, reached = strong.prediction, cheap.cost + strong.cost, PAIRED_TIERS
    else:
        label, cost, reached = cheap.prediction, cheap.cost, 1
    return CascadeDecision(
        label=label,
        accepted=label != NONE,
        reached=reached,
        cost=cost,
        reason="selected" if label != NONE else "clarification",
    )
