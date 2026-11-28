# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise scratch fixtures through the production compiler and protected executor."""

from __future__ import annotations

from datetime import date
from typing import Literal
from urllib.parse import quote

import pytest

from datakeel.core.errors import ValidationError
from datakeel.core.metric_models import (
    CompileRequest,
    DimensionDefinition,
    Measure,
    MetricCard,
    MetricDefinition,
    MetricTime,
    QueryLimits,
    TimeRange,
)
from datakeel.core.metric_verify_models import (
    FixtureColumn,
    FixtureProfile,
    MetricVerificationRequest,
    SqlWitness,
)
from datakeel.harness.metric_verify import replay_witness, verify_metric
from datakeel.harness.metric_verify_fixture import open_fixture
from datakeel.harness.metric_verify_fixture_pg import (
    PostgresUnavailableError,
    postgres_binary_directory,
)
from datakeel.metrics.compiler import compile_metric


def _request(
    dialect: Literal["sqlite", "postgres"] = "sqlite",
    schema: str = "main",
) -> MetricVerificationRequest:
    table = f"test/{quote(schema, safe='')}/{quote('review data', safe='')}"
    amount = 'gross "total"'
    measure = Measure(table=table, column=f"{table}/{quote(amount, safe='')}", aggregation="sum")
    definition = MetricDefinition(
        id="gross",
        name="Gross",
        owner="reviewer",
        description="Fixture",
        measure=measure,
        time=MetricTime(column=f"{table}/day"),
    )
    return MetricVerificationRequest(
        metric=MetricCard(definition=definition),
        profile=FixtureProfile(
            columns=(
                FixtureColumn(name=amount, kind="integer", minimum=0, maximum=10),
                FixtureColumn(name="day", kind="timestamp"),
                FixtureColumn(name="id", kind="integer"),
                FixtureColumn(name="recorded", kind="date"),
                FixtureColumn(name="fee", kind="real"),
            ),
            primary_key=("id",),
            unique_keys=(("recorded", "fee"),),
        ),
        query=CompileRequest(
            dialect=dialect,
            time_grain="quarter",
            time_range=TimeRange(start=date(2026, 1, 1), end=date(2026, 4, 1)),
        ),
    )


@pytest.mark.parametrize("dialect", ["sqlite", "postgres"])
def test_fixture_runs_native_query_and_replaces_complete_instance(
    dialect: Literal["sqlite", "postgres"],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Execute once per physical dialect with typed, quoted rows at a quarter boundary."""
    monkeypatch.setenv("DATAKEEL_DATABASE_URL", "sqlite:////nonexistent/business.sqlite")
    monkeypatch.setenv("PGHOST", "do-not-use.invalid")
    request = _request(dialect, 'Quoted "schema"' if dialect == "postgres" else "main")
    query = compile_metric(request.metric, [], request.query)
    rows = (
        (5, "2026-01-01 01:00:00", 1, "2026-01-01", 3.25),
        (4, "2026-03-31 23:59:59", 2, "2026-01-02", 3.25),
        (10, "2026-04-01 00:00:00", 3, None, 3.25),
    )
    try:
        with open_fixture(request) as fixture:
            assert fixture.db_version
            first, second = fixture.execute(rows, (query, query), QueryLimits())
            assert first.rows == [["2026-01-01", 9]]
            assert first == second
            assert fixture.execute((), (query,), QueryLimits())[0].rows == []
            if dialect == "postgres":
                rights = query.model_copy(
                    update={
                        "sql": "SELECT CURRENT_USER, current_setting('transaction_read_only')",
                    }
                )
                assert fixture.execute((), (rights,), QueryLimits())[0].rows == [
                    ["metric_reader", "on"]
                ]
    except PostgresUnavailableError as exc:
        pytest.skip(str(exc))


@pytest.mark.parametrize(
    ("dialect", "schema", "message"),
    [
        ("sqlite", "other", "main schema"),
        ("postgres", "pg_catalog", "System schemas"),
        ("postgres", "x" * 64, "truncate"),
    ],
)
def test_fixture_rejects_unavailable_schema_before_database_setup(
    dialect: Literal["sqlite", "postgres"], schema: str, message: str
) -> None:
    """Only supported, non-system namespaces are eligible for fixture installation."""
    with pytest.raises(ValueError, match=message), open_fixture(_request(dialect, schema)):
        pass


def test_fixture_rejects_invalid_rows_and_preserves_production_select_validation() -> None:
    """Illegal keys, overflow and dialect mismatches cannot produce verification evidence."""
    request = _request()
    query = compile_metric(request.metric, [], request.query)
    row = (1, "2026-01-01 01:00:00", 1, None, None)
    with open_fixture(request) as fixture:
        with pytest.raises(ValueError, match="key"):
            fixture.execute((row, row), (query,), QueryLimits())
        with pytest.raises(ValueError, match="row budget"):
            fixture.execute((row,) * 9, (query,), QueryLimits())
        with pytest.raises(ValueError, match="dialect"):
            fixture.execute((), (query.model_copy(update={"dialect": "postgres"}),), QueryLimits())
        with pytest.raises(ValidationError, match="SELECT statement"):
            fixture.execute((), (query.model_copy(update={"sql": "VALUES (1)"}),), QueryLimits())


def test_private_postgres_verifies_calendar_groups_and_replays_revision_witness() -> None:
    """Verify native PostgreSQL NULL-last grouping and reproduce a genuine revision difference."""
    try:
        postgres_binary_directory()
    except PostgresUnavailableError as exc:
        pytest.skip(str(exc))

    request = _request("postgres", "public")
    metric = request.metric.definition
    dimension = DimensionDefinition(id="amount", name="Amount", column=metric.measure.column)
    grouped = metric.model_copy(update={"dimensions": ["amount"]})
    request = request.model_copy(
        update={
            "metric": MetricCard(definition=grouped),
            "dimensions": (dimension,),
            "ordered": True,
            "max_instances": 24,
        }
    )
    grains: tuple[Literal["day", "month", "quarter", "year"], ...] = (
        "day",
        "month",
        "quarter",
        "year",
    )
    for grain in grains:
        query = request.query.model_copy(update={"group_by": ["amount"], "time_grain": grain})
        control = verify_metric(request.model_copy(update={"query": query}))
        assert control.status == "NO_COUNTEREXAMPLE_WITHIN_BUDGET", control.reason
        assert "gross@1:measure:null" in control.coverage
        assert control.db_version

    revision = grouped.model_copy(
        update={
            "version": 2,
            "measure": grouped.measure.model_copy(update={"aggregation": "count"}),
        }
    )
    changed = request.model_copy(
        update={
            "metric": MetricCard(definition=revision),
            "reference_metric": request.metric,
        }
    )
    result = verify_metric(changed)
    assert result.status == "COUNTEREXAMPLE", result.reason
    assert result.witness is not None
    assert result.witness.difference == "revision"
    assert len(result.witness.rows) == 1
    replayed = replay_witness(SqlWitness.model_validate_json(result.witness.model_dump_json()))
    assert replayed.status == "COUNTEREXAMPLE", replayed.reason
