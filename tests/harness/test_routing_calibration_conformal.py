# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Deterministic finite-sample and abstention checks for complete-vocabulary replay."""

from datetime import UTC, datetime, timedelta
from decimal import ROUND_UP, Decimal, localcontext
from fractions import Fraction
from math import inf, nan

import pytest
from pydantic import ValidationError

from datakeel.core.routing_calibration_models import (
    CalibrationObservation,
    ReplayInput,
    RoutingContext,
    TierReplay,
    TierSpec,
)
from datakeel.harness.routing_conformal import (
    finite_sample_quantile,
    fit_conformal,
    route_conformal,
)

NOW = datetime(2026, 1, 1, tzinfo=UTC)
EXPIRY = NOW + timedelta(days=1)
VOCABULARY = ("sort", "index", "audit", "archive", "NONE")


def _context(tiers: int = 2, vocabulary: tuple[str, ...] = VOCABULARY) -> RoutingContext:
    return RoutingContext(
        tiers=tuple(TierSpec(model=f"model-{i}", draws=2) for i in range(tiers)),
        revision="fixture-v1",
        vocabulary=vocabulary,
    )


def _replay(context: RoutingContext, *samples: tuple[str, str]) -> ReplayInput:
    return ReplayInput(
        context=context,
        tiers=tuple(
            TierReplay(samples=pair, prediction=pair[0], cost=Decimal(i + 1))
            for i, pair in enumerate(samples)
        ),
    )


def _calibration(
    replay: ReplayInput, n: int, truth: str = "sort"
) -> tuple[CalibrationObservation, ...]:
    return tuple(
        CalibrationObservation(family=f"family-{i}", truth=truth, replay=replay) for i in range(n)
    )


def test_rank_and_order_statistic_are_exact_and_do_not_clamp() -> None:
    """A decimal boundary must not add one rank, and unavailable ranks return infinity."""
    scores = (0.8, 0.6, 0.3, 0.2, 0.7, 0.1, 0.4, 0.9, 0.5)
    assert finite_sample_quantile(scores, Decimal("0.7")) == 0.3
    assert finite_sample_quantile(scores, Decimal("0.0999999999999999999999")) == inf
    assert finite_sample_quantile((), Decimal("0.5")) == inf
    for invalid in (nan, inf, -0.1, 1.1):
        with pytest.raises(ValueError, match="scores"):
            finite_sample_quantile((invalid,), Decimal("0.5"))


def test_infinite_rank_escalates_and_charges_all_draws() -> None:
    """Even unanimous samples cannot commit when there are too few calibration units."""
    replay = _replay(_context(), ("archive", "archive"), ("archive", "archive"))
    table = fit_conformal(_calibration(replay, 1), alpha=Decimal("0.1"), expires_at=EXPIRY)
    assert all(t.cutoff is None and t.rank == t.n + 1 for t in table.thresholds)
    decision = route_conformal(table, replay, as_of=NOW)
    assert decision.prediction_sets == (VOCABULARY, VOCABULARY)
    assert (decision.accepted, decision.label, decision.cost) == (False, "NONE", Decimal(3))


def test_finite_ties_in_set_and_calibration_order_are_deterministic() -> None:
    """All tied labels at the threshold enter in vocabulary order, even below top three."""
    ctx = _context()
    rows = _calibration(_replay(ctx, ("sort", "NONE"), ("sort", "sort")), 4)
    table = fit_conformal(rows, alpha=Decimal("0.4"), expires_at=EXPIRY)
    assert table == fit_conformal(rows[::-1], alpha=Decimal("0.4"), expires_at=EXPIRY)
    assert tuple(t.cutoff for t in table.thresholds) == (0.5, 0)
    first = route_conformal(table, _replay(ctx, ("NONE", "archive"), ("audit", "audit")), as_of=NOW)
    second = route_conformal(
        table, _replay(ctx, ("archive", "NONE"), ("audit", "audit")), as_of=NOW
    )
    assert first == second
    assert first.prediction_sets == (("archive", "NONE"), ("audit",))
    assert (first.accepted, first.reached, first.label, first.cost) == (True, 2, "audit", 3)
    direct = route_conformal(
        table, _replay(ctx, ("archive", "archive"), ("sort", "sort")), as_of=NOW
    )
    assert direct.prediction_sets == (("archive",),)
    assert (direct.label, direct.reached, direct.cost) == ("archive", 1, 1)


def test_neither_empty_nor_multiple_set_can_force_a_last_tier_answer() -> None:
    """A tied plurality at the final tier yields clarification, as does an empty set."""
    ctx = _context()
    replay = _replay(ctx, ("sort", "sort"), ("sort", "audit"))
    rows = _calibration(replay, 4)
    table = fit_conformal(rows, alpha=Decimal("0.4"), expires_at=EXPIRY)
    ambiguous = _replay(ctx, ("index", "audit"), ("sort", "audit"))
    decision = route_conformal(table, ambiguous, as_of=NOW)
    assert decision.prediction_sets == ((), ("sort", "audit"))
    assert (decision.reason, decision.label, decision.accepted) == ("exhausted", "NONE", False)
    strict = fit_conformal(
        _calibration(_replay(ctx, ("sort", "sort"), ("sort", "sort")), 4),
        alpha=Decimal("0.4"),
        expires_at=EXPIRY,
    )
    empty = route_conformal(strict, ambiguous, as_of=NOW)
    assert empty.prediction_sets == ((), ())
    assert (empty.reason, empty.accepted) == ("exhausted", False)


def test_calibrating_unseen_truth_puts_even_zero_count_labels_in_set() -> None:
    """Omitted draws get score one and remain calibrated over the entire label space."""
    ctx = _context(1)
    replay = _replay(ctx, ("audit", "audit"))
    table = fit_conformal(_calibration(replay, 1), alpha=Decimal("0.5"), expires_at=EXPIRY)
    assert table.thresholds[0].cutoff == 1.0
    decision = route_conformal(table, replay, as_of=NOW)
    assert decision.prediction_sets == (VOCABULARY,)
    assert decision.accepted is False


def test_all_none_is_a_real_label_and_terminates_without_a_workflow() -> None:
    """A calibrated NONE singleton stops early and is recorded as an abstention."""
    ctx = _context()
    replay = _replay(ctx, ("NONE", "NONE"), ("NONE", "NONE"))
    table = fit_conformal(
        _calibration(replay, 4, truth="NONE"), alpha=Decimal("0.4"), expires_at=EXPIRY
    )
    decision = route_conformal(table, replay, as_of=NOW)
    assert decision.prediction_sets == (("NONE",),)
    assert (decision.label, decision.accepted, decision.reason) == ("NONE", False, "singleton_none")
    assert decision.reached == 1
    assert decision.cost == 1


def test_expiry_new_workflow_changed_model_and_missing_table_abstain() -> None:
    """A previous context cannot silently authorize a rollout with a new pool or vocabulary."""
    ctx = _context()
    replay = _replay(ctx, ("audit", "audit"), ("audit", "audit"))
    table = fit_conformal(_calibration(replay, 4), alpha=Decimal("0.4"), expires_at=EXPIRY)
    new_workflow = _context(vocabulary=(*VOCABULARY, "new"))
    new_model = RoutingContext(
        tiers=(ctx.tiers[0], TierSpec(model="replacement", draws=2)),
        revision=ctx.revision,
        vocabulary=VOCABULARY,
    )
    for replacement in (new_workflow, new_model):
        supplied = _replay(replacement, ("audit", "audit"), ("audit", "audit"))
        decision = route_conformal(table, supplied, as_of=NOW)
        assert (decision.accepted, decision.reason, decision.cost) == (False, "context_mismatch", 1)
    assert route_conformal(table, replay, as_of=EXPIRY).reason == "expired_table"
    missing = route_conformal(None, replay, as_of=NOW)
    assert (missing.reason, missing.label, missing.reached) == ("missing_table", "NONE", 1)
    assert missing.prediction_sets == ()


def test_fit_rejects_mixed_contexts_duplicate_families_and_empty_splits() -> None:
    """Repeated paraphrases from one family cannot inflate the effective calibration n."""
    ctx = _context(1)
    row = _calibration(_replay(ctx, ("sort", "sort")), 1)[0]
    novel = _calibration(_replay(_context(1, (*VOCABULARY, "new")), ("sort", "new")), 1)[0]
    for split, problem in (((), "nonempty"), ((row, row), "family"), ((row, novel), "context")):
        with pytest.raises(ValueError, match=problem):
            fit_conformal(split, alpha=Decimal("0.3"), expires_at=EXPIRY)
    with pytest.raises(ValidationError):
        _calibration(row.replay, 1, truth="missing")


def test_three_tier_allocation_never_rounds_above_total_budget() -> None:
    """A repeating decimal splits conservatively even if the caller prefers rounding up."""
    ctx = _context(3)
    replay = _replay(ctx, ("sort", "sort"), ("sort", "sort"), ("sort", "sort"))
    rows = _calibration(replay, 30)
    with localcontext() as arithmetic:
        arithmetic.prec = 5
        arithmetic.rounding = ROUND_UP
        table = fit_conformal(rows, alpha=Decimal("0.1"), expires_at=EXPIRY)
    alphas = tuple(Fraction(t.alpha) for t in table.thresholds)
    assert 0 < sum(alphas) <= Fraction(1, 10)
    assert len(set(alphas)) == 1
    for invalid in ("0", "1", "-0.1", "NaN", "Infinity"):
        with pytest.raises(ValueError, match="budget"):
            fit_conformal(rows, alpha=Decimal(invalid), expires_at=EXPIRY)


def test_infinite_rank_defers_even_when_vocabulary_has_only_none() -> None:
    """The infinite cutoff has an explicit deferral rule independent of set size."""
    ctx = _context(vocabulary=("NONE",))
    replay = _replay(ctx, ("NONE", "NONE"), ("NONE", "NONE"))
    table = fit_conformal(
        _calibration(replay, 1, truth="NONE"), alpha=Decimal("0.1"), expires_at=EXPIRY
    )
    decision = route_conformal(table, replay, as_of=NOW)
    assert decision.prediction_sets == (("NONE",), ("NONE",))
    assert (decision.reason, decision.reached, decision.accepted) == ("exhausted", 2, False)


def test_third_tier_runs_after_two_deferrals_and_bills_every_batch() -> None:
    """Use each tier's own threshold, with zero evidence from the gold label at replay."""
    ctx = _context(3)
    unanimous = ("sort", "sort")
    rows = _calibration(_replay(ctx, unanimous, ("sort", "NONE"), unanimous), 4)
    table = fit_conformal(rows, alpha=Decimal("0.6"), expires_at=EXPIRY)
    replay = _replay(ctx, ("audit", "archive"), ("index", "audit"), ("archive", "archive"))
    decision = route_conformal(table, replay, as_of=NOW)
    assert decision.prediction_sets == ((), ("index", "audit"), ("archive",))
    assert (decision.label, decision.reached, decision.cost) == ("archive", 3, 6)


def test_exchangeable_holdout_can_hit_joint_bound_with_every_acceptance_wrong() -> None:
    """Enumerate all ten equally likely holdouts; the joint and selective errors differ."""
    correct = ("sort", "sort")
    wrong = ("audit", "audit")
    tie = ("sort", "audit")
    ctx = _context()
    rows = tuple(
        CalibrationObservation(family=f"base-{i}", truth="sort", replay=_replay(ctx, small, large))
        for i, (small, large) in enumerate(
            [(wrong, correct)] * 2 + [(tie, wrong)] * 2 + [(correct, correct)] * 6
        )
    )
    accepted = errors = 0
    budget = Decimal("0.4")
    for i, test in enumerate(rows):
        table = fit_conformal(rows[:i] + rows[i + 1 :], alpha=budget, expires_at=EXPIRY)
        decision = route_conformal(table, test.replay, as_of=NOW)
        accepted += decision.accepted
        errors += decision.accepted and decision.label != test.truth
    assert Fraction(errors, len(rows)) == Fraction(budget)
    assert Fraction(errors, accepted) == 1
