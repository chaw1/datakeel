# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Hand-calculated obligations for the independent metric semantics."""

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
    FixtureRows,
    MetricVerificationRequest,
)
from datakeel.harness.metric_verify_reference import evaluate, results_equal

_TABLE = "example/main/sales"
_AMOUNT = f"{_TABLE}/amount"
_TIME = f"{_TABLE}/booked"
_REGION = f"{_TABLE}/ship%20region"
_STATUS = f"{_TABLE}/state"


def _request(
    aggregation: str = "sum",
    *,
    query: CompileRequest | None = None,
    filters: tuple[MetricFilter, ...] = (),
    measure: str = _AMOUNT,
    kind: str = "integer",
) -> MetricVerificationRequest:
    metric = MetricDefinition(
        id="value",
        name="Value",
        owner="Fixture",
        description="Synthetic",
        measure=Measure.model_validate(
            {"aggregation": aggregation, "column": measure, "table": _TABLE}
        ),
        filters=list(filters),
        time=MetricTime(column=_TIME),
        dimensions=["region", "state", "booking"],
    )
    return MetricVerificationRequest(
        profile=FixtureProfile(
            columns=(
                FixtureColumn.model_validate({"name": "amount", "kind": kind}),
                FixtureColumn(name="booked", kind="timestamp"),
                FixtureColumn(name="ship region", kind="text"),
                FixtureColumn(name="state", kind="text"),
            )
        ),
        metric=MetricCard(definition=metric),
        query=query or CompileRequest(),
        dimensions=(
            DimensionDefinition(id="region", name="Region", column=_REGION),
            DimensionDefinition(id="state", name="State", column=_STATUS),
            DimensionDefinition(id="booking", name="Booking", column=_TIME),
        ),
    )


def _run(request: MetricVerificationRequest, rows: FixtureRows) -> QueryResult:
    return evaluate(request, request.metric, rows)


@pytest.mark.parametrize(
    ("aggregation", "expected", "empty"),
    [
        ("sum", 9, None),
        ("count", 3, 0),
        ("avg", 3.0, None),
        ("min", 2, None),
        ("max", 5, None),
        ("count_distinct", 2, 0),
    ],
)
def test_aggregate_repeated_missing_and_empty(
    aggregation: str, expected: Scalar, empty: Scalar
) -> None:
    """An empty global population still emits one row with its typed aggregate identity."""
    request = _request(aggregation)
    values = (None, 2, 2, 5)
    rows = tuple((v, None, None, None) for v in values)
    actual = _run(request, rows)
    assert results_equal(actual, QueryResult(columns=["value"], rows=[[expected]]), ordered=True)
    assert _run(request, ()).rows == [[empty]]
    assert _run(request, rows[:1]).rows == [[empty]]


def test_fractional_average_and_exact_integer_sum() -> None:
    """Integer input retains exact summation and a fractional average."""
    rows = ((1, None, None, None), (2, None, None, None))
    assert _run(_request("avg"), rows).rows == [[1.5]]
    large = 2**31 - 1
    assert _run(_request(), ((large, None, None, None), *rows)).rows == [[large + 3]]


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        (MetricFilter(column=_AMOUNT, value=None), 0),
        (MetricFilter(column=_AMOUNT, op="ne", value=None), 3),
        (MetricFilter(column=_AMOUNT, value=2), 2),
        (MetricFilter(column=_AMOUNT, op="ne", value=2), 1),
        (MetricFilter(column=_AMOUNT, op="gte", value=2), 3),
        (MetricFilter(column=_AMOUNT, op="lte", value=2), 2),
        (MetricFilter(column=_AMOUNT, op="gte", value=None), 0),
        (MetricFilter(column=_AMOUNT, op="lte", value=None), 0),
        (MetricFilter(column=_AMOUNT, op="in", value=[]), 0),
        (MetricFilter(column=_AMOUNT, op="in", value=[None]), 0),
        (MetricFilter(column=_AMOUNT, op="in", value=[2, None]), 2),
    ],
)
def test_each_filter_operator(condition: MetricFilter, expected: int) -> None:
    """Apply three-valued row selection before counting nonmissing measures."""
    rows = tuple((n, None, None, None) for n in [None, 2, 2, 5])
    request = _request("count", query=CompileRequest(filters=[condition]))
    assert _run(request, rows).rows == [[expected]]


def test_registered_filter_request_filter_and_null_dimension_slice() -> None:
    """The three population restrictions jointly select only the intended duplicate rows."""
    request = _request(
        query=CompileRequest(
            group_by=["region", "state"],
            slices=[DimensionSlice(dimension_id="region", value=None)],
            filters=[MetricFilter(column=_AMOUNT, op="gte", value=3)],
        ),
        filters=(MetricFilter(column=_STATUS, value="closed"),),
    )
    rows = (
        (1, None, None, "closed"),
        (3, None, "west", "closed"),
        (3, None, None, "open"),
        (3, None, None, "closed"),
        (3, None, None, "closed"),
    )
    assert _run(request, rows) == QueryResult(
        columns=["ship region", "state", "value"], rows=[[None, "closed", 6]]
    )
    assert _run(request, ()).rows == []


def test_half_open_range_uses_selected_timestamp_to_the_second() -> None:
    """Select both midnight start and the final second of leap day while excluding midnight end."""
    interval = TimeRange(start=date(2024, 2, 28), end=date(2024, 3, 1))
    request = _request(query=CompileRequest(time_range=interval))
    times = (
        "2024-02-27 23:59:59",
        "2024-02-28 00:00:00",
        "2024-02-29 23:59:59",
        "2024-03-01 00:00:00",
        None,
    )
    rows = tuple((2**i, instant, None, None) for i, instant in enumerate(times))
    assert _run(request, rows).rows == [[6]]


@pytest.mark.parametrize(
    ("grain", "first", "second"),
    [
        ("day", "2024-03-31", "2024-04-01"),
        ("month", "2024-03-01", "2024-04-01"),
        ("quarter", "2024-01-01", "2024-04-01"),
        ("year", "2024-01-01", "2024-01-01"),
    ],
)
@pytest.mark.parametrize("dialect", ["sqlite", "postgres"])
def test_calendar_groups_and_native_null_order(
    grain: str, first: str, second: str, dialect: str
) -> None:
    """The last day of Q1 and first of Q2 use calendar labels, respecting native NULL order."""
    query = CompileRequest.model_validate({"dialect": dialect, "time_grain": grain})
    request = _request(query=query)
    rows = (
        (3, "2024-04-01 00:00:00", None, None),
        (2, None, None, None),
        (1, "2024-03-31 23:59:59", None, None),
    )
    dated: list[list[Scalar]] = [[first, 4]] if first == second else [[first, 1], [second, 3]]
    expected: list[list[Scalar]] = (
        [[None, 2], *dated] if dialect == "sqlite" else [*dated, [None, 2]]
    )
    assert _run(request, rows) == QueryResult(columns=["time_bucket", "value"], rows=expected)


@pytest.mark.parametrize(
    ("dialect", "stamp"),
    [("sqlite", "2024-02-29 17:25:58"), ("postgres", "2024-02-29T17:25:58")],
)
def test_raw_temporal_projection_follows_executor_result_type(dialect: str, stamp: str) -> None:
    """Native datetime wire serialization differs from SQLite's text representation."""
    query = CompileRequest.model_validate({"group_by": ["booking"], "dialect": dialect})
    request = _request("max", measure=_TIME, query=query)
    assert _run(request, ((0, "2024-02-29 17:25:58", None, None),)).rows == [[stamp, stamp]]


@pytest.mark.parametrize(
    ("case", "rows"),
    [
        (_request("avg", measure=_REGION), ()),
        (_request(query=CompileRequest(group_by=["unknown"])), ()),
        (_request(filters=(MetricFilter(column=_AMOUNT, op="in", value=["2"]),)), ()),
        (_request(), ((1, "tomorrow", "", ""),)),
    ],
)
def test_unsupported_contracts_never_become_reference_answers(
    case: MetricVerificationRequest, rows: FixtureRows
) -> None:
    """Report unsupported type/coercion, missing dimensions and malformed timestamps."""
    with pytest.raises(ValueError, match=r".+"):
        _run(case, rows)


def _result(*values: Scalar) -> QueryResult:
    return QueryResult(columns=["value"], rows=[[v] for v in values])


def test_comparison_preserves_bag_multiplicity_scalar_types_and_contract_order() -> None:
    """Compare equal support with different counts, and equal numerics of different types."""
    left = _result(1, 1, 2)
    assert results_equal(left, _result(2, 1, 1), ordered=False)
    assert not results_equal(left, _result(2, 1, 1), ordered=True)
    assert not results_equal(left, _result(1, 2, 2), ordered=False)
    assert not results_equal(
        QueryResult(columns=["value"], rows=[[True]]), _result(1), ordered=False
    )
    assert not results_equal(_result(1), _result(1.0), ordered=False)
    assert not results_equal(_result(2**53 + 1), _result(2**53), ordered=False)
    assert not results_equal(_result(1), QueryResult(columns=["other"], rows=[[1]]), ordered=False)


def test_float_tolerance_applies_to_result_and_group_keys_remain_exact() -> None:
    """Matching permutations must consume duplicates and restrict tolerance to the output value."""
    delta = 0.75e-12
    left = _result(0.0, delta)
    assert results_equal(left, _result(2 * delta, delta), ordered=False)
    assert not results_equal(left, _result(2 * delta, delta), ordered=True)
    lhs = QueryResult(columns=["key", "value"], rows=[[0.0, 2.0]])
    rhs = QueryResult(columns=["key", "value"], rows=[[delta, 2.0]])
    assert not results_equal(lhs, rhs, ordered=False)
    with pytest.raises(ValueError, match="truncated"):
        results_equal(left, left.model_copy(update={"truncated": True}), ordered=False)


@pytest.mark.parametrize("aggregation", ["sum", "avg"])
def test_floating_aggregation_with_unstable_cancellation_is_unresolved(aggregation: str) -> None:
    """Sequential and compensated binary64 sums can legally disagree on this same population."""
    request = _request(aggregation, kind="real")
    unstable = ((1e16, None, None, None), (1.0, None, None, None), (-1e16, None, None, None))
    with pytest.raises(ValueError, match="lose more precision"):
        _run(request, unstable)
    stable = ((1.5, None, None, None), (-2.25, None, None, None))
    assert _run(request, stable).rows == [[-0.75 if aggregation == "sum" else -0.375]]


def test_nonfinite_and_ragged_observations_are_unresolved_even_if_cardinality_differs() -> None:
    """Malformed observations cannot become replayable refutations or bounded agreement."""
    with pytest.raises(ValueError, match="Nonfinite"):
        results_equal(_result(float("inf")), _result(), ordered=False)
    with pytest.raises(ValueError, match="width"):
        results_equal(QueryResult(columns=["value"], rows=[[]]), _result(), ordered=True)
    assert not results_equal(_result(1.0), _result(1.0 + 1e-14), ordered=False, approximate=False)


def test_real_column_literal_must_have_a_portable_numeric_representation() -> None:
    """A large integer may promote differently under PostgreSQL and SQLite comparisons."""
    request = _request(
        "count",
        kind="real",
        query=CompileRequest(filters=[MetricFilter(column=_AMOUNT, value=2**53 + 1)]),
    )
    with pytest.raises(ValueError, match="comparison literal"):
        _run(request, ())


@pytest.mark.parametrize(
    ("op", "literal", "expected"),
    [
        ("eq", True, 2),
        ("ne", True, 1),
        ("gte", True, 2),
        ("lte", False, 1),
        ("in", [None, False], 1),
        ("eq", None, 0),
        ("ne", None, 3),
    ],
)
def test_boolean_filters_on_a_nullable_duplicated_domain(
    op: str, literal: Scalar | list[Scalar], expected: int
) -> None:
    """Select typed booleans and count only the non-NULL values that survive."""
    condition = MetricFilter.model_validate({"column": _AMOUNT, "op": op, "value": literal})
    case = _request("count", kind="boolean", query=CompileRequest(filters=[condition]))
    rows = tuple((v, None, None, None) for v in [None, True, False, True])
    assert _run(case, rows).rows == [[expected]]


@pytest.mark.parametrize(
    ("field_kind", "value"),
    [("boolean", 1), ("boolean", 0.0), ("integer", True), ("real", False)],
)
def test_boolean_and_numeric_filters_cannot_share_literals(field_kind: str, value: Scalar) -> None:
    """Python equalities such as True == 1 do not make a filter portable to a different field."""
    query = CompileRequest(filters=[MetricFilter(column=_AMOUNT, value=value)])
    with pytest.raises(ValueError, match="comparison literal"):
        _run(_request("count", query=query, kind=field_kind), ())


@pytest.mark.parametrize(
    ("dialect", "aggregation", "message"),
    [
        ("sqlite", "sum", "integer or real"),
        ("sqlite", "avg", "integer or real"),
        ("postgres", "min", "PostgreSQL has no"),
        ("postgres", "max", "PostgreSQL has no"),
    ],
)
def test_unsupported_boolean_aggregates_are_unresolved(
    dialect: str, aggregation: str, message: str
) -> None:
    """The approved numeric SUM/AVG and PostgreSQL MIN/MAX domains exclude boolean measures."""
    query = CompileRequest.model_validate({"dialect": dialect})
    with pytest.raises(ValueError, match=message):
        _run(_request(aggregation, query=query, kind="boolean"), ())


def test_postgres_reference_groups_keep_boolean_wire_type() -> None:
    """PostgreSQL preserves boolean keys and places the NULL group last."""
    query = CompileRequest(dialect="postgres", group_by=["flag"])
    case = _request("count_distinct", kind="boolean", query=query)
    definition = case.metric.definition.model_copy(update={"dimensions": ["flag"]})
    case = case.model_copy(
        update={
            "metric": MetricCard(definition=definition),
            "dimensions": (DimensionDefinition(id="flag", name="Flag", column=_AMOUNT),),
        }
    )
    rows = tuple((v, None, None, None) for v in [True, None, True, False])
    expected = QueryResult(columns=["amount", "value"], rows=[[False, 1], [True, 1], [None, 0]])
    assert results_equal(_run(case, rows), expected, ordered=True, approximate=False)
