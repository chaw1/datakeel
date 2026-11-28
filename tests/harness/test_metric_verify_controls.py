# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Native SQLite controls and revision/request cross-products on synthetic fixtures."""

from datetime import date

import pytest

from datakeel.core.metric_models import (
    CompileRequest,
    DimensionDefinition,
    DimensionSlice,
    Measure,
    MetricCard,
    MetricDefinition,
    MetricFilter,
    MetricTime,
    QueryResult,
    Scalar,
    TimeRange,
)
from datakeel.core.metric_verify_models import (
    FixtureColumn,
    FixtureProfile,
    MetricVerificationRequest,
)
from datakeel.harness.metric_verify import replay_witness, verify_metric
from datakeel.harness.metric_verify_fixture import open_fixture
from datakeel.harness.metric_verify_fixture_pg import (
    PostgresUnavailableError,
    postgres_binary_directory,
)
from datakeel.harness.metric_verify_reference import evaluate, results_equal
from datakeel.metrics.compiler import compile_metric
from datakeel.metrics.verify_candidates import candidate_instances

_TABLE = "fixture/main/orders"
_AMOUNT = f"{_TABLE}/amount"
_SHIPPED = f"{_TABLE}/shipped"
_BOOKED = f"{_TABLE}/booked"
_STATE = f"{_TABLE}/state"
_RULE = MetricFilter(column=_STATE, value="closed")
_AGREEMENT = "NO_COUNTEREXAMPLE_WITHIN_BUDGET"


def _case(
    aggregation: str, query: CompileRequest, *, max_instances: int = 16
) -> MetricVerificationRequest:
    metric = MetricDefinition(
        id="sales",
        name="Sales",
        description="Assigned to booking date",
        owner="Retail",
        version=1,
        measure=Measure.model_validate(
            {"aggregation": aggregation, "table": _TABLE, "column": _AMOUNT}
        ),
        time=MetricTime(column=_BOOKED),
        dimensions=["state"],
    )
    return MetricVerificationRequest(
        metric=MetricCard(definition=metric),
        dimensions=(
            DimensionDefinition(id="state", name="State", column=_STATE, values=["closed", "open"]),
        ),
        query=query,
        profile=FixtureProfile(
            columns=(
                FixtureColumn(name="amount", kind="integer"),
                FixtureColumn(name="booked", kind="date"),
                FixtureColumn(name="shipped", kind="timestamp"),
                FixtureColumn(name="state", kind="text"),
            )
        ),
        ordered=True,
        max_instances=max_instances,
    )


@pytest.mark.parametrize("aggregation", ["sum", "count", "avg", "min", "max", "count_distinct"])
@pytest.mark.parametrize("grain", ["day", "month", "quarter", "year"])
def test_native_aggregation_calendar_and_ordered_groups(aggregation: str, grain: str) -> None:
    """Every native aggregate/grain combination agrees on empty, missing and duplicated data."""
    query = CompileRequest.model_validate({"group_by": ["state"], "time_grain": grain})
    result = verify_metric(_case(aggregation, query))
    assert result.status == _AGREEMENT, result.reason or result.witness
    assert {"duplicate_rows", "sales@1:measure:null", "row_count:8"} <= set(result.coverage)


@pytest.mark.parametrize(
    "condition",
    [
        _RULE,
        MetricFilter(column=_STATE, op="ne", value="open"),
        MetricFilter(column=_STATE, op="in", value=["closed", None]),
        MetricFilter(column=_STATE, op="in", value=[]),
        MetricFilter(column=_STATE, value=None),
        MetricFilter(column=_STATE, op="ne", value=None),
        MetricFilter(column=_AMOUNT, op="gte", value=1),
        MetricFilter(column=_AMOUNT, op="lte", value=2),
    ],
)
def test_native_typed_filter_controls(condition: MetricFilter) -> None:
    """Each filter operator, including nullable and empty memberships, agrees on native SQLite."""
    request = _case("count", CompileRequest(filters=[condition]))
    result = verify_metric(request)
    assert result.status == _AGREEMENT, result.reason or result.witness


def test_slice_and_registered_filter_are_equivalent_on_same_native_snapshot() -> None:
    """Two independently authored input forms produce equal native and reference rows."""
    sliced = _case(
        "sum",
        CompileRequest(slices=[DimensionSlice(dimension_id="state", value="closed")]),
    )
    definition = sliced.metric.definition.model_copy(update={"filters": [_RULE]})
    registered = sliced.model_copy(
        update={"metric": MetricCard(definition=definition), "query": CompileRequest()}
    )
    queries = tuple(
        compile_metric(case.metric, list(case.dimensions), case.query)
        for case in (sliced, registered)
    )
    with open_fixture(sliced) as fixture:
        for rows in candidate_instances(sliced):
            left, right = fixture.execute(rows, queries, sliced.limits)
            assert left == right
            assert results_equal(left, evaluate(sliced, sliced.metric, rows), ordered=True)
            assert results_equal(right, evaluate(registered, registered.metric, rows), ordered=True)


def _revised(old: MetricCard, change: str) -> MetricCard:
    definition = old.definition
    updates = {
        "metadata": {"description": "New display wording", "synonyms": ["Sales total"]},
        "filter": {"filters": [_RULE]},
        "time_field": {"time": MetricTime(column=_SHIPPED)},
        "aggregation": {"measure": definition.measure.model_copy(update={"aggregation": "max"})},
    }[change]
    return MetricCard(definition=definition.model_copy(update={**updates, "version": 2}))


@pytest.mark.parametrize("change", ["metadata", "filter", "time_field", "aggregation"])
@pytest.mark.parametrize(
    "query",
    [
        CompileRequest(time_range=TimeRange(start=date(2024, 1, 1), end=date(2024, 4, 1))),
        CompileRequest(
            group_by=["state"],
            time_grain="month",
            time_range=TimeRange(start=date(2024, 4, 1), end=date(2024, 7, 1)),
        ),
    ],
    ids=["old-quarter-total", "new-monthly-by-state"],
)
def test_historical_and_revised_definition_cross_requested_periods(
    change: str, query: CompileRequest
) -> None:
    """Both revisions execute the requested reporting interval under the same native snapshot."""
    old_case = _case("sum", query, max_instances=32)
    old = verify_metric(old_case)
    assert old.status == _AGREEMENT
    revised = old_case.model_copy(
        update={
            "reference_metric": old_case.metric,
            "metric": _revised(old_case.metric, change),
            "prior_scope_digest": old.scope.scope_digest,
        }
    )
    current = verify_metric(revised)
    assert current.evidence_binding == "stale"
    assert current.scope.reference_version == 1
    assert current.scope.metric_version == 2
    if change == "metadata":
        assert current.status == _AGREEMENT, current.reason or current.witness
        assert current.scope.definition_digest != current.scope.reference_digest
    else:
        assert current.status == "COUNTEREXAMPLE", current.reason
        assert current.witness is not None
        assert current.witness.difference == "revision"
        assert current.witness.actual != current.witness.expected
        assert replay_witness(current.witness).status == "COUNTEREXAMPLE"


def test_same_scope_rechecks_current_evidence_binding() -> None:
    """Resupplying the same scope digest still executes the selected instances."""
    case = _case("sum", CompileRequest(), max_instances=4)
    old = verify_metric(case)
    assert old.status == _AGREEMENT
    current = verify_metric(case.model_copy(update={"prior_scope_digest": old.scope.scope_digest}))
    assert current.evidence_binding == "current"
    assert current.status == _AGREEMENT
    assert current.instances == old.instances == case.max_instances


@pytest.mark.parametrize("dialect", ["sqlite", "postgres"])
def test_private_native_group_order_including_null(dialect: str) -> None:
    """Execute explicit NULL/text groups on the selected native engine in its private fixture."""
    query = CompileRequest.model_validate({"dialect": dialect, "group_by": ["state"]})
    case = _case("sum", query)
    compiled = compile_metric(case.metric, list(case.dimensions), query)
    rows = ((1, None, None, "b"), (3, None, None, None), (2, None, None, "a"))
    asc = [["a", 2], ["b", 1]]
    expected = [[None, 3], *asc] if dialect == "sqlite" else [*asc, [None, 3]]
    if dialect == "postgres":
        try:
            postgres_binary_directory()
        except PostgresUnavailableError as exc:
            pytest.skip(str(exc))
    with open_fixture(case) as fixture:
        (result,) = fixture.execute(rows, (compiled,), case.limits)
    assert result.rows == expected
    assert result == evaluate(case, case.metric, rows)


@pytest.mark.parametrize(
    ("aggregation", "slice_value", "expected"),
    [
        ("count_distinct", "all", [[None, 0], [0, 1], [1, 1]]),
        ("min", "all", [[None, None], [0, 0], [1, 1]]),
        ("max", "all", [[None, None], [0, 0], [1, 1]]),
        ("count", None, [[None, 0]]),
        ("count", True, [[1, 2]]),
        ("count", False, [[0, 1]]),
    ],
)
def test_sqlite_boolean_projection_grouping_and_slices(
    aggregation: str, slice_value: Scalar, expected: list[list[Scalar]]
) -> None:
    """SQLite exposes integer boolean projections and retains NULL, duplicates and slice types."""
    slices = (
        [] if slice_value == "all" else [DimensionSlice(dimension_id="state", value=slice_value)]
    )
    case = _case(aggregation, CompileRequest(group_by=["state"], slices=slices))
    profile = FixtureProfile(
        columns=(*case.profile.columns[:-1], FixtureColumn(name="state", kind="boolean"))
    )
    definition = case.metric.definition
    revised = definition.model_copy(
        update={"measure": definition.measure.model_copy(update={"column": _STATE})}
    )
    case = case.model_copy(update={"metric": MetricCard(definition=revised), "profile": profile})
    compiled = compile_metric(case.metric, list(case.dimensions), case.query)
    rows = tuple((1, None, None, value) for value in (True, None, True, False))
    with open_fixture(case) as fixture:
        (native,) = fixture.execute(rows, (compiled,), case.limits)
    hand = QueryResult(columns=["state", "value"], rows=expected)
    assert results_equal(native, hand, ordered=True, approximate=False)
    assert results_equal(evaluate(case, case.metric, rows), hand, ordered=True, approximate=False)
    checked = verify_metric(case)
    assert checked.status == _AGREEMENT, checked.reason or checked.witness
