# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Offline replay fixtures with hand-computable error, reliability, cost and usage."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from datakeel.core.errors import ValidationError
from datakeel.core.routing_calibration_models import (
    CalibrationObservation,
    FeatureSignal,
    ReplayInput,
    RoutingContext,
    TierReplay,
    TierSpec,
)
from datakeel.harness.routing_calibration import fit_isotonic, tune_escalation
from datakeel.harness.routing_calibration_eval import evaluate_conformal, evaluate_isotonic
from datakeel.harness.routing_conformal import fit_conformal

_NOW = datetime(2026, 1, 1, tzinfo=UTC)
_EXPIRES = _NOW + timedelta(days=30)
_CONTEXT = RoutingContext(
    vocabulary=("sort", "chart", "NONE"),
    tiers=(TierSpec(model="small", draws=2), TierSpec(model="strong", draws=2)),
    revision="replay-v1",
)
_SORT = ("sort", "sort")
_CHART = ("chart", "chart")
_MIXED = ("sort", "chart")
_UNCLEAR = ("NONE", "sort")


def _case(
    family: str,
    truth: str,
    small: tuple[str, ...],
    strong: tuple[str, ...],
    score: float | None = None,
) -> CalibrationObservation:
    cheap = TierReplay(
        prediction=small[0],
        samples=small,
        cost=Decimal(2),
        signal=None if score is None else FeatureSignal(mode="feature_score", score=score),
        tokens=3,
        latency_ms=2,
    )
    large = TierReplay(
        prediction=strong[0], samples=strong, cost=Decimal(5), tokens=7, latency_ms=5
    )
    return CalibrationObservation(
        family=family, truth=truth, replay=ReplayInput(context=_CONTEXT, tiers=(cheap, large))
    )


def _isotonic_fit() -> tuple[CalibrationObservation, ...]:
    return (
        _case("fit-0", "sort", _SORT, _SORT, 0),
        _case("fit-1", "sort", _SORT, _SORT, 0.5),
        _case("fit-2", "sort", _CHART, _SORT, 0.5),
        _case("fit-3", "sort", _CHART, _SORT, 1),
    )


def _conformal_fit() -> tuple[CalibrationObservation, ...]:
    return tuple(_case(f"cf-{k}", "sort", _SORT, _SORT) for k in range(4))


def _test_cases() -> tuple[CalibrationObservation, ...]:
    return (
        _case("eval-0", "sort", _SORT, _CHART, 0),
        _case("eval-1", "sort", _CHART, _SORT, 0.5),
        _case("eval-2", "chart", _MIXED, _CHART, 1),
        _case("eval-3", "NONE", _UNCLEAR, _UNCLEAR),
    )


def test_conformal_report_uses_explicit_error_denominators_and_declared_bins() -> None:
    """One wrong singleton, two correct singletons, one abstention and three forecasts."""
    table = fit_conformal(_conformal_fit(), alpha=Decimal("0.4"), expires_at=_EXPIRES)
    isotonic = fit_isotonic(_isotonic_fit(), expires_at=_EXPIRES)
    report = evaluate_conformal(
        table, _test_cases(), as_of=_NOW, error_table=isotonic, bin_edges=(0, 0.5, 1)
    )
    assert (report.samples, report.accepted, report.accepted_errors) == (4, 3, 1)
    assert report.selective_error == pytest.approx(1 / 3)
    assert report.joint_accepted_error_rate == 0.25
    assert report.accepted_coverage == 0.75
    assert report.abstention_rate == 0.25
    assert report.joint_error_bound == Decimal("0.4")
    assert (report.calibration_count, report.bin_counts) == (3, (1, 2))
    assert report.bin_edges == (0, 0.5, 1)
    assert report.brier_score == pytest.approx(0.25 / 3)
    assert report.ece == pytest.approx(0.5 / 3)


def test_cost_report_charges_all_reached_batches_and_measures_the_baseline() -> None:
    """Two of four strong batches are replayed and both have the cheap charge already incurred."""
    table = fit_conformal(_conformal_fit(), alpha=Decimal("0.4"), expires_at=_EXPIRES)
    report = evaluate_conformal(table, _test_cases(), as_of=_NOW)
    assert report.tier_calls == (4, 2)
    assert report.expected_cost == Decimal("4.5")
    assert report.always_strong_cost == Decimal(5)
    assert (report.mean_tokens, report.p95_latency_ms) == (6.5, 7)
    assert report.strong_accepted_coverage == 0.75
    assert report.strong_selective_error == pytest.approx(1 / 3)
    hard = evaluate_conformal(table, _test_cases()[2:], as_of=_NOW)
    assert hard.expected_cost == Decimal(7) > hard.always_strong_cost


def test_missing_forecasts_and_no_acceptance_have_explicit_denominators() -> None:
    """Neither zero selective error nor perfect Brier can be inferred from no decisions."""
    row = _case("unknown", "NONE", ("NONE", "NONE"), ("NONE", "NONE"))
    report = evaluate_conformal(None, [row], as_of=_NOW)
    assert report.accepted_coverage == 0
    assert report.joint_accepted_error_rate == 0
    assert report.abstention_rate == 1
    assert report.selective_error is None
    assert report.strong_selective_error is None
    assert report.brier_score is report.ece is report.joint_error_bound is None
    assert report.calibration_count == sum(report.bin_counts) == 0
    assert report.expected_cost == Decimal(2)


def test_isotonic_fit_tune_test_partitions_and_policy_replay() -> None:
    """A costly observed high-score error justifies adding the strong model only in that group."""
    table = fit_isotonic(_isotonic_fit(), expires_at=_EXPIRES)
    tune = (
        _case("tune-easy", "sort", _SORT, _CHART, 0),
        _case("tune-hard", "sort", _CHART, _SORT, 1),
    )
    policy = tune_escalation(table, tune, as_of=_NOW, error_penalty=Decimal(20))
    rows = (
        _case("eval-easy", "sort", _SORT, _CHART, 0),
        _case("eval-hard", "chart", _SORT, _CHART, 1),
    )
    report = evaluate_isotonic(policy, rows, as_of=_NOW)
    assert report.accepted_coverage == 1
    assert report.selective_error == report.ece == report.brier_score == 0
    assert report.joint_error_bound is None
    assert report.tier_calls == (2, 1)
    assert report.expected_cost == Decimal("4.5")
    for seen in (tune[0], _isotonic_fit()[0]):
        with pytest.raises(ValidationError, match="families"):
            evaluate_isotonic(policy, (seen,), as_of=_NOW)


def test_replay_rejects_training_families_for_either_supplied_table() -> None:
    """Mutations retain their base family and cannot leak into the evaluation split."""
    table = fit_conformal(_conformal_fit(), alpha=Decimal("0.4"), expires_at=_EXPIRES)
    isotonic = fit_isotonic(_isotonic_fit(), expires_at=_EXPIRES)
    for seen in (_conformal_fit()[0], _isotonic_fit()[0]):
        mutated = _case(seen.family, "sort", _MIXED, _CHART)
        with pytest.raises(ValidationError, match="families"):
            evaluate_conformal(table, (mutated,), as_of=_NOW, error_table=isotonic)


def test_replay_with_expiry_or_changed_context_abstains_and_suppresses_bound() -> None:
    """The effective bound applies only to the exact frozen context during artifact validity."""
    table = fit_conformal(_conformal_fit(), alpha=Decimal("0.4"), expires_at=_EXPIRES)
    row = _test_cases()[0]
    context = _CONTEXT.model_copy(update={"revision": "new-prompt"})
    changed = row.model_copy(update={"replay": row.replay.model_copy(update={"context": context})})
    expired = evaluate_conformal(table, (row,), as_of=_EXPIRES)
    drifted = evaluate_conformal(table, (changed,), as_of=_NOW)
    for report in (expired, drifted):
        assert report.joint_error_bound is None
        assert report.accepted == 0
        assert report.expected_cost == Decimal(2)
    with pytest.raises(ValidationError, match="context"):
        evaluate_conformal(table, (row, changed), as_of=_NOW)


def test_partial_usage_only_counts_reached_tiers_and_reports_unknown_measurements() -> None:
    """Unknown strong-tier meters are irrelevant until the request escalates."""
    table = fit_conformal(_conformal_fit(), alpha=Decimal("0.4"), expires_at=_EXPIRES)
    easy, hard = _test_cases()[0], _test_cases()[2]
    for row in (easy, hard):
        small, large = row.replay.tiers
        unmetered = large.model_copy(update={"tokens": None, "latency_ms": None})
        replay = row.replay.model_copy(update={"tiers": (small, unmetered)})
        report = evaluate_conformal(table, [row.model_copy(update={"replay": replay})], as_of=_NOW)
        expected = (3, 2) if row == easy else (None, None)
        assert (report.mean_tokens, report.p95_latency_ms) == expected


@pytest.mark.parametrize("edges", [(), (0,), (0, 0.5, 0.5, 1), (0.25, 1), (0, float("nan"), 1)])
def test_invalid_declared_bin_edges_are_rejected(edges: tuple[float, ...]) -> None:
    """ECE requires finite, ordered, nonempty-width bins covering all error probabilities."""
    with pytest.raises(ValidationError, match="bin edges"):
        evaluate_isotonic(None, _test_cases(), as_of=_NOW, bin_edges=edges)


def test_empty_replay_is_rejected() -> None:
    """Costs and empirical rates need at least one observation."""
    with pytest.raises(ValidationError, match="at least one"):
        evaluate_conformal(None, (), as_of=_NOW)


def test_variable_costs_use_the_actual_escalated_subset() -> None:
    """Escalating the expensive subset charges its own batch prices."""
    table = fit_conformal(_conformal_fit(), alpha=Decimal("0.4"), expires_at=_EXPIRES)
    easy, hard = _test_cases()[0], _test_cases()[2]
    small, large = hard.replay.tiers
    large = large.model_copy(update={"cost": Decimal("15.75")})
    hard = hard.model_copy(
        update={"replay": hard.replay.model_copy(update={"tiers": (small, large)})}
    )
    report = evaluate_conformal(table, (easy, hard), as_of=_NOW)
    assert report.tier_calls == (2, 1)
    assert report.expected_cost == Decimal("9.875")  # (2 + 2 + 15.75) / 2
    assert report.always_strong_cost == Decimal("10.375")  # (5 + 15.75) / 2


def _with_strong_point_price(row: CalibrationObservation, price: Decimal) -> CalibrationObservation:
    small, strong = row.replay.tiers
    strong = strong.model_copy(update={"point_cost": price})
    replay = row.replay.model_copy(update={"tiers": (small, strong)})
    return row.model_copy(update={"replay": replay})


def test_sampling_cost_changes_comparison_with_a_single_strong_prediction() -> None:
    """Both tiers record two draws per request; the standalone prediction costs less."""
    table = fit_conformal(_conformal_fit(), alpha=Decimal("0.4"), expires_at=_EXPIRES)
    rows = _test_cases()
    batch = evaluate_conformal(table, rows, as_of=_NOW)
    priced = tuple(_with_strong_point_price(row, Decimal("2.50")) for row in rows)
    point = evaluate_conformal(table, priced, as_of=_NOW)
    assert point.tier_calls == batch.tier_calls == (4, 2)
    assert (batch.always_strong_basis, point.always_strong_basis) == (
        "recorded_batch",
        "recorded_point",
    )
    assert point.expected_cost == batch.expected_cost == Decimal("4.50")
    assert point.always_strong_cost == Decimal("2.50") < point.expected_cost
    assert batch.always_strong_cost == Decimal(5) > batch.expected_cost


def test_partially_recorded_strong_point_baseline_is_rejected() -> None:
    """Zero is a known point charge and cannot be silently pooled with a full-batch charge."""
    first, second = _test_cases()[:2]
    with pytest.raises(ValidationError, match="point costs"):
        evaluate_isotonic(None, (_with_strong_point_price(first, Decimal(0)), second), as_of=_NOW)
