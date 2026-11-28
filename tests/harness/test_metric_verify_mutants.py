# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Refute eight semantic mutation families with legal, independently replayed witnesses."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pytest

from datakeel.core.metric_models import (
    CompiledQuery,
    CompileRequest,
    DimensionDefinition,
    Measure,
    MetricCard,
    MetricDefinition,
    MetricFilter,
    MetricTime,
    TimeRange,
)
from datakeel.core.metric_verify_models import (
    FixtureColumn,
    FixtureProfile,
    MetricVerificationRequest,
    MetricVerificationResult,
    SqlWitness,
)
from datakeel.harness import metric_verify
from datakeel.metrics.compiler import compile_metric
from datakeel.metrics.verify_candidates import validate_rows

_TABLE = "bench/main/events"
_AMOUNT = f"{_TABLE}/amount"
_STATUS = f"{_TABLE}/status"


def verification_request() -> MetricVerificationRequest:
    """Build a frozen generated-table benchmark independent of registered source configuration."""
    metric = MetricDefinition(
        id="sales",
        name="Sales",
        description="Included sale amounts",
        owner="Fixture",
        time=MetricTime(column=f"{_TABLE}/event_day"),
        measure=Measure(table=_TABLE, column=_AMOUNT, aggregation="sum"),
        filters=[MetricFilter(column=_STATUS, value="included")],
        dimensions=["region"],
    )
    return MetricVerificationRequest(
        metric=MetricCard(definition=metric),
        query=CompileRequest(time_range=TimeRange(start=date(2024, 3, 1), end=date(2024, 4, 1))),
        profile=FixtureProfile(
            columns=(
                FixtureColumn(name="amount", kind="integer"),
                FixtureColumn(name="event_day", kind="date"),
                FixtureColumn(name="posted_day", kind="date"),
                FixtureColumn(name="status", kind="text"),
                FixtureColumn(name="region", kind="text"),
                FixtureColumn(name="id", kind="integer"),
            ),
            primary_key=("id",),
        ),
        dimensions=(DimensionDefinition(id="region", name="Region", column=f"{_TABLE}/region"),),
    )


@dataclass(frozen=True)
class _Mutant:
    name: str
    before: str
    after: str
    rows: int
    aggregation: str = "sum"


_MUTANTS = (
    _Mutant("omit_registered_filter", '"status" = :p0 AND ', "", 1),
    _Mutant("inclusive_upper_boundary", '"event_day" <', '"event_day" <=', 1),
    _Mutant("wrong_time_field", '"event_day"', '"posted_day"', 1),
    _Mutant("count_star", 'COUNT("amount")', "COUNT(*)", 1, "count"),
    _Mutant("omit_distinct", "COUNT(DISTINCT ", "COUNT(", 2, "count_distinct"),
    _Mutant("wrong_aggregate", "SUM(", "MAX(", 2),
    _Mutant(
        "duplicate_result_rows",
        'GROUP BY "region"',
        'GROUP BY "region", "id"',
        2,
        "min",
    ),
    _Mutant(
        "integer_division",
        'AVG("amount")',
        '(SUM("amount") / COUNT("amount")) * 1.0',
        2,
        "avg",
    ),
)


def _contract(mutant: _Mutant) -> MetricVerificationRequest:
    request = verification_request()
    metric = request.metric.definition
    measure = Measure.model_validate(
        {**metric.measure.model_dump(), "aggregation": mutant.aggregation}
    )
    filters = list(metric.filters)
    query = request.query
    if mutant.name == "duplicate_result_rows":
        filters.append(MetricFilter(column=_AMOUNT, value=1))
        query = query.model_copy(update={"group_by": ["region"]})
    altered = metric.model_copy(update={"measure": measure, "filters": filters})
    return request.model_copy(update={"metric": MetricCard(definition=altered), "query": query})


type _Compile = Callable[[MetricCard, list[DimensionDefinition], CompileRequest], CompiledQuery]


def _compile_mutant(mutant: _Mutant) -> _Compile:
    def compile_damaged(
        metric: MetricCard, dimensions: list[DimensionDefinition], request: CompileRequest
    ) -> CompiledQuery:
        query = compile_metric(metric, dimensions, request)
        assert mutant.before in query.sql
        return query.model_copy(update={"sql": query.sql.replace(mutant.before, mutant.after)})

    return compile_damaged


def _replay(result: MetricVerificationResult, expected_size: int) -> SqlWitness:
    assert result.status == "COUNTEREXAMPLE", result.reason
    assert result.witness is not None
    witness = SqlWitness.model_validate_json(result.witness.model_dump_json())
    assert len(witness.rows) == expected_size
    validate_rows(witness.request.profile, witness.rows)
    replay = metric_verify.replay_witness(witness)
    assert replay.status == "COUNTEREXAMPLE", replay.reason
    assert replay.instances == 1
    assert replay.witness == witness
    return witness


@pytest.mark.parametrize("mutant", _MUTANTS, ids=lambda case: case.name)
def test_sql_mutation_has_replayable_minimal_witness(
    mutant: _Mutant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run the correct compiler first, mutate one clause, then replay without the mutation."""
    request = _contract(mutant)
    control = metric_verify.verify_metric(request)
    assert control.status == "NO_COUNTEREXAMPLE_WITHIN_BUDGET", control.reason
    assert control.instances == request.max_instances
    with monkeypatch.context() as patch:
        patch.setattr(metric_verify, "compile_metric", _compile_mutant(mutant))
        result = metric_verify.verify_metric(request)
    witness = _replay(result, mutant.rows)
    assert witness.difference == "compiler"
    assert witness.actual.rows != witness.expected.rows
    if mutant.name == "duplicate_result_rows":
        assert {tuple(row) for row in witness.actual.rows} == {
            tuple(row) for row in witness.expected.rows
        }
        assert len(witness.actual.rows) == 2
        assert len(witness.expected.rows) == 1
    elif mutant.name == "inclusive_upper_boundary":
        assert witness.rows[0][1] == "2024-04-01"
    elif mutant.name == "count_star":
        assert witness.rows[0][0] is None
    elif mutant.name == "omit_distinct":
        assert witness.rows[0][0] == witness.rows[1][0]
    elif mutant.name == "wrong_time_field":
        assert witness.rows[0][1] != witness.rows[0][2]


def test_old_evidence_cannot_mask_a_revised_population() -> None:
    """The old control passes; the changed approval filter needs new evidence and a legal row."""
    request = verification_request()
    old = metric_verify.verify_metric(request)
    assert old.status == "NO_COUNTEREXAMPLE_WITHIN_BUDGET", old.reason
    change = {
        "version": 2,
        "filters": [MetricFilter(column=_STATUS, value="pending")],
    }
    updated = request.metric.definition.model_copy(update=change)
    comparison = request.model_copy(
        update={
            "metric": MetricCard(definition=updated),
            "reference_metric": request.metric,
            "prior_scope_digest": old.scope.scope_digest,
        }
    )
    result = metric_verify.verify_metric(comparison)
    assert result.evidence_binding == "stale"
    witness = _replay(result, 1)
    assert witness.difference == "revision"
    assert witness.rows[0][3] in {"included", "pending"}


@pytest.mark.parametrize(
    ("name", "minimum"),
    [(case.name, case.rows) for case in _MUTANTS] + [("stale_revision", 1)],
)
def test_saved_counterexample_replays_on_fresh_fixture(name: str, minimum: int) -> None:
    """Replay the published minimized corpus directly, using only each frozen artifact."""
    corpus = Path(__file__).parents[1] / "metrics" / "witnesses"
    witness = SqlWitness.model_validate_json((corpus / f"{name}.json").read_bytes())
    assert len(witness.rows) == minimum
    validate_rows(witness.request.profile, witness.rows)
    result = metric_verify.replay_witness(witness)
    assert result.status == "COUNTEREXAMPLE", result.reason
    assert result.instances == 1
