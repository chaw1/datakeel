# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Deterministic PAVA, uncertainty transport, and paired-cost decision tests."""

from datetime import UTC, datetime
from decimal import Decimal
from itertools import pairwise, product
from math import log

import pytest
from pydantic import ValidationError

from datakeel.core.routing_calibration_models import (
    CalibrationObservation,
    FeatureSignal,
    ReplayInput,
    RoutingContext,
    TierReplay,
    TierSpec,
    TopTwoSignal,
)
from datakeel.harness.routing_calibration import (
    calibrated_error,
    fit_isotonic,
    pava,
    route_isotonic,
    tune_escalation,
    uncertainty_score,
)

_NOW = datetime(2026, 11, 1, tzinfo=UTC)
_EXPIRY = datetime(2026, 12, 1, tzinfo=UTC)
_CONTEXT = RoutingContext(
    vocabulary=("inspect", "export", "NONE"),
    tiers=(TierSpec(model="small", draws=1), TierSpec(model="strong", draws=1)),
    revision="replay-1",
)


def _observation(
    family: str, score: float, cheap: str = "inspect", strong: str = "inspect"
) -> CalibrationObservation:
    return CalibrationObservation(
        family=family,
        truth="inspect",
        replay=ReplayInput(
            context=_CONTEXT,
            tiers=(
                TierReplay(
                    prediction=cheap,
                    samples=(cheap,),
                    cost=Decimal("0.1"),
                    signal=FeatureSignal(score=score),
                ),
                TierReplay(prediction=strong, samples=(strong,), cost=Decimal(2)),
            ),
        ),
    )


def _replace_signal(
    observation: CalibrationObservation, signal: TopTwoSignal | FeatureSignal | None
) -> CalibrationObservation:
    first, second = observation.replay.tiers
    tiers = (first.model_copy(update={"signal": signal}), second)
    return observation.model_copy(
        update={"replay": observation.replay.model_copy(update={"tiers": tiers})}
    )


def test_pava_matches_minmax_oracle_for_all_four_point_binary_sequences() -> None:
    """Check pooled and unpooled curves against the interval-mean characterization."""
    scores = (0.0, 0.25, 0.5, 1.0)
    for labels in product((True, False), repeat=len(scores)):
        observations = tuple(zip(scores, labels, strict=True))
        ends, rates = pava(observations)
        assert (ends, rates) == pava(observations[::-1])
        assert all(a < b for a, b in pairwise(rates))
        for i, score in enumerate(scores):
            expected = max(
                min(sum(labels[a : b + 1]) / (b - a + 1) for b in range(i, len(labels)))
                for a in range(i + 1)
            )
            assert (
                next(rate for end, rate in zip(ends, rates, strict=True) if score <= end)
                == expected
            )


def test_pava_weights_equal_scores_and_revisits_earlier_blocks() -> None:
    """Two errors at a tied score have twice the weight of one correct prediction."""
    observations = ((0.9, True), (0.1, False), (0.4, False), (0.3, True), (0.3, True))
    assert pava(observations) == ((0.1, 0.4, 0.9), (0.0, 2 / 3, 1.0))


@pytest.mark.parametrize("score", [-0.1, 1.1, float("nan"), float("inf")])
def test_pava_rejects_invalid_raw_scores(score: float) -> None:
    """A non-probability cannot enter the calibration artifact."""
    with pytest.raises(ValueError, match="scores"):
        pava(((score, False),))


def test_pava_requires_a_nonempty_binary_error_target() -> None:
    """Non-binary targets cannot produce an empirical probability of error."""
    with pytest.raises(ValueError, match="observations"):
        pava(())
    with pytest.raises(ValueError, match="binary"):
        pava(((0.5, 2),))


def test_ucci_uses_token_probabilities_then_mean_margin() -> None:
    """Distances between log probabilities are different from probability margins."""
    signal = TopTwoSignal(logprobs=((log(0.8), log(0.1)), (log(0.4), log(0.3))))
    assert uncertainty_score(signal) == pytest.approx(0.6)
    assert uncertainty_score(FeatureSignal(score=0.7)) == 0.7
    observed = _replace_signal(_observation("logprob-family", 0.0), signal)
    table = fit_isotonic((observed,), expires_at=_EXPIRY)
    assert table.mode == "top_two_logprob"
    assert table.endpoints == pytest.approx((0.6,))
    assert calibrated_error(table, observed.replay, as_of=_NOW) == 0


@pytest.mark.parametrize(
    "pairs",
    [(), ((-2.0, -1.0),), ((0.1, -1.0),), ((float("nan"), -1.0),)],
)
def test_ucci_rejects_invalid_greedy_order_or_missing_token_evidence(
    pairs: tuple[tuple[float, float], ...],
) -> None:
    """Only actual ordered per-token alternatives are usable in top-two mode."""
    with pytest.raises(ValidationError):
        TopTwoSignal(logprobs=pairs)


def test_isotonic_uses_inclusive_upper_endpoint_and_saturates_outside_training() -> None:
    """The documented step applies to low extremes, knots, gaps, and high extremes."""
    table = fit_isotonic(
        (_observation("fit-1", 0.2), _observation("fit-2", 0.8, "export")), expires_at=_EXPIRY
    )
    for score, expected in ((0, 0), (0.2, 0), (0.21, 1), (0.8, 1), (1, 1)):
        assert calibrated_error(table, _observation("eval", score).replay, as_of=_NOW) == expected


def test_fit_rejects_missing_and_mixed_uncertainty_modes() -> None:
    """Feature adaptation and token evidence represent distinct calibration populations."""
    feature = _observation("fit-1", 0.3)
    logprobs = _replace_signal(feature, TopTwoSignal(logprobs=((log(0.7), log(0.2)),)))
    for rows in ((), (_replace_signal(feature, None),), (feature, logprobs)):
        with pytest.raises(ValueError, match=r"observations|signal|mode"):
            fit_isotonic(rows, expires_at=_EXPIRY)


def test_paired_threshold_respects_cost_selected_subset_and_inclusive_ties() -> None:
    """Keep a cheap correct answer even when its expensive peer is systematically wrong."""
    fit = (_observation("fit-1", 0.1), _observation("fit-2", 0.9, "export"))
    table = fit_isotonic(fit, expires_at=_EXPIRY)
    held_out = (_observation("easy", 0.1, strong="export"), _observation("hard", 0.9, "export"))
    policy = tune_escalation(table, held_out, as_of=_NOW, error_penalty=Decimal(5))
    assert policy.max_accepted_error == 0
    easy, hard = (route_isotonic(policy, row.replay, as_of=_NOW) for row in held_out)
    assert (easy.label, easy.reached, easy.cost) == ("inspect", 1, Decimal("0.1"))
    assert (hard.label, hard.reached, hard.cost) == ("inspect", 2, Decimal("2.1"))
    keep_all = tune_escalation(table, held_out, as_of=_NOW, error_penalty=Decimal(0))
    assert keep_all.max_accepted_error == 1


def test_paired_selection_can_escalate_all_and_abstain_after_strong_none() -> None:
    """The always-escalate candidate can win even when calibrated probability is zero."""
    table = fit_isotonic((_observation("fit", 0.0),), expires_at=_EXPIRY)
    policy = tune_escalation(
        table, (_observation("tune", 0.0, "export"),), as_of=_NOW, error_penalty=Decimal(5)
    )
    assert policy.max_accepted_error is None
    replay = _observation("eval", 0.0, strong="NONE").replay
    abstained = route_isotonic(policy, replay, as_of=_NOW)
    assert (abstained.label, abstained.accepted, abstained.cost) == ("NONE", False, Decimal("2.1"))


def test_tuning_keeps_equal_fitted_probabilities_inseparable() -> None:
    """One lucky replay at a tied score cannot define its own threshold."""
    table = fit_isotonic((_observation("fit", 0.1),), expires_at=_EXPIRY)
    paired = (_observation("a", 0.2), _observation("b", 0.8, "export"))
    for order in (paired, paired[::-1]):
        policy = tune_escalation(table, order, as_of=_NOW, error_penalty=Decimal(5))
        assert policy.max_accepted_error is None
    with pytest.raises(ValueError, match="current"):
        tune_escalation(table, paired, as_of=_EXPIRY, error_penalty=Decimal(1))


def test_paired_tuning_rejects_partition_leakage_and_invalid_costs() -> None:
    """Each paraphrase family belongs to exactly one fit, tune, or evaluation split."""
    table = fit_isotonic((_observation("family", 0.2),), expires_at=_EXPIRY)
    variant = _observation("family", 0.7, "export")
    with pytest.raises(ValueError, match="overlap"):
        tune_escalation(table, (variant,), as_of=_NOW, error_penalty=Decimal(1))
    for penalty in (Decimal(-1), Decimal("NaN"), Decimal("Infinity")):
        with pytest.raises(ValueError, match="error_penalty"):
            tune_escalation(table, (_observation("new", 0.3),), as_of=_NOW, error_penalty=penalty)


def test_changed_or_stale_calibration_always_returns_explicit_clarification() -> None:
    """A table is usable only for its declared vocabulary, pool, signal mode and lifetime."""
    table = fit_isotonic((_observation("fit", 0.1),), expires_at=_EXPIRY)
    policy = tune_escalation(
        table, (_observation("tune", 0.1),), as_of=_NOW, error_penalty=Decimal(1)
    )
    row = _observation("eval", 0.5)
    changed_pool = _CONTEXT.model_copy(update={"tiers": tuple(reversed(_CONTEXT.tiers))})
    expanded = _CONTEXT.model_copy(update={"vocabulary": (*_CONTEXT.vocabulary, "new-workflow")})
    logprobs = TopTwoSignal(logprobs=((log(0.7), log(0.2)),))
    scenarios = (
        (None, row.replay, _NOW),
        (policy, row.replay, _EXPIRY),
        (policy, row.replay.model_copy(update={"context": changed_pool}), _NOW),
        (policy, row.replay.model_copy(update={"context": expanded}), _NOW),
        (policy, _replace_signal(row, None).replay, _NOW),
        (policy, _replace_signal(row, logprobs).replay, _NOW),
    )
    for artifact, replay, as_of in scenarios:
        result = route_isotonic(artifact, replay, as_of=as_of)
        assert not result.accepted
        assert (result.label, result.reached, result.cost) == ("NONE", 1, Decimal("0.1"))
