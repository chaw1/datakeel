# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Interpret the frozen metric grammar on typed Python rows, independently of SQL."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from fractions import Fraction
from math import isclose, isfinite
from sys import float_info
from typing import TYPE_CHECKING
from urllib.parse import unquote

from datakeel.core.errors import ValidationError
from datakeel.core.metric_models import MetricFilter, QueryResult
from datakeel.metrics.verify_constraints import validate_rows

if TYPE_CHECKING:
    from datakeel.core.metric_models import CompileRequest, MetricCard, Scalar
    from datakeel.core.metric_verify_models import (
        FixtureColumn,
        FixtureRows,
        MetricVerificationRequest,
    )

_FLOAT_TOLERANCE = 1e-12


def _typed_key(value: Scalar) -> tuple[str, int | float, str]:
    if isinstance(value, str):
        return ("str", 0, value)
    return (type(value).__name__, 0 if value is None else value, "")


def _row_key(row: list[Scalar]) -> tuple[tuple[str, int | float, str], ...]:
    return tuple(_typed_key(value) for value in row)


def _cell_equal(left: Scalar, right: Scalar, *, approximate: bool) -> bool:
    if approximate and isinstance(left, float) and isinstance(right, float):
        return isclose(left, right, rel_tol=_FLOAT_TOLERANCE, abs_tol=_FLOAT_TOLERANCE)
    return _typed_key(left) == _typed_key(right)


def _validate_result(result: QueryResult) -> None:
    if result.truncated:
        msg = "A truncated result cannot establish agreement or a counterexample"
        raise ValidationError(msg)
    if any(len(row) != len(result.columns) for row in result.rows):
        msg = "Result width differs from its projected columns"
        raise ValidationError(msg)
    if any(isinstance(v, float) and not isfinite(v) for row in result.rows for v in row):
        msg = "Nonfinite database output is outside the reference contract"
        raise ValidationError(msg)


def results_equal(
    left: QueryResult, right: QueryResult, *, ordered: bool, approximate: bool = True
) -> bool:
    """Compare typed rows with multiplicity and exact keys, optionally tolerating float error."""
    for result in (left, right):
        _validate_result(result)
    if left.columns != right.columns or len(left.rows) != len(right.rows):
        return False
    lhs = left.rows if ordered else sorted(left.rows, key=_row_key)
    rhs = right.rows if ordered else sorted(right.rows, key=_row_key)
    last = len(left.columns) - 1
    for x, y in zip(lhs, rhs, strict=True):
        if any(
            not _cell_equal(a, b, approximate=approximate and i == last)
            for i, (a, b) in enumerate(zip(x, y, strict=True))
        ):
            return False
    return True


def _validate_literal(value: Scalar, column: FixtureColumn) -> None:
    if value is None or (isinstance(value, bool) and column.kind == "boolean"):
        return
    if isinstance(value, str):
        if column.kind == "text":
            return
        if column.kind == "date" and date.fromisoformat(value).isoformat() == value:
            return
        if column.kind == "timestamp":
            instant = datetime.fromisoformat(value)
            if instant.tzinfo is None and instant.isoformat(" ", timespec="seconds") == value:
                return
    if isinstance(value, int | float) and not isinstance(value, bool):
        if column.kind == "integer" and isfinite(value):
            return
        if column.kind == "real" and isfinite(value) and float(value) == value:
            return
    msg = f"Unsupported {column.kind} comparison literal for {column.name}"
    raise ValidationError(msg)


@dataclass(frozen=True)
class _Layout:
    measure: int
    time: int
    groups: tuple[int, ...]
    conditions: tuple[tuple[int, MetricFilter], ...]


def _layout(request: MetricVerificationRequest, card: MetricCard) -> _Layout:
    metric = card.definition
    dimensions = {d.id: d.column for d in request.dimensions if d.id in metric.dimensions}
    fields = {col.name: i for i, col in enumerate(request.profile.columns)}

    def index(column: str) -> int:
        table, _, name = column.rpartition("/")
        if table != metric.measure.table or unquote(name) not in fields:
            msg = f"Missing reference column {column}"
            raise ValidationError(msg)
        return fields[unquote(name)]

    registered = {metric.measure.column, metric.time.column, *dimensions.values()}
    registered.update(condition.column for condition in metric.filters)
    if card.status != "resolved" or any(f.column not in registered for f in request.query.filters):
        msg = "Unresolved metric or unregistered query filter"
        raise ValidationError(msg)
    try:
        groups = tuple(index(dimensions[key]) for key in request.query.group_by)
        slices = [
            MetricFilter(column=dimensions[s.dimension_id], value=s.value)
            for s in request.query.slices
        ]
    except KeyError as exc:
        msg = f"Unregistered dimension {exc}"
        raise ValidationError(msg) from exc
    conditions = tuple(
        (index(f.column), f) for f in [*metric.filters, *request.query.filters, *slices]
    )
    for i, condition in conditions:
        values = condition.value if isinstance(condition.value, list) else [condition.value]
        for value in values:
            _validate_literal(value, request.profile.columns[i])
    layout = _Layout(index(metric.measure.column), index(metric.time.column), groups, conditions)
    measure_kind = request.profile.columns[layout.measure].kind
    _validate_aggregate(metric.measure.aggregation, measure_kind, request.query.dialect)
    if (request.query.time_range or request.query.time_grain) and request.profile.columns[
        layout.time
    ].kind not in {"date", "timestamp"}:
        msg = "Calendar ranges and groups require a date or timestamp field"
        raise ValidationError(msg)
    return layout


def _validate_aggregate(aggregation: str, kind: str, dialect: str) -> None:
    if aggregation in {"avg", "sum"} and kind not in {"integer", "real"}:
        msg = "SUM and AVG require an integer or real measure"
        raise ValidationError(msg)
    if dialect == "postgres" and kind == "boolean" and aggregation in {"min", "max"}:
        msg = "PostgreSQL has no built-in MIN or MAX for a boolean measure"
        raise ValidationError(msg)


def _matches(left: Scalar, condition: MetricFilter) -> bool:
    right = condition.value
    if isinstance(right, list):
        return left is not None and left in right
    if right is None:
        return (condition.op == "eq" and left is None) or (
            condition.op == "ne" and left is not None
        )
    if left is None:
        return False
    if condition.op in {"eq", "ne"}:
        return (left == right) == (condition.op == "eq")
    if isinstance(left, int | float) and isinstance(right, int | float):
        return left >= right if condition.op == "gte" else left <= right
    if isinstance(left, str) and isinstance(right, str):
        return left >= right if condition.op == "gte" else left <= right
    msg = "Incompatible comparison types"
    raise ValidationError(msg)


def _date_part(value: Scalar) -> date | None:
    return date.fromisoformat(value[:10]) if isinstance(value, str) else None


def _kept(row: tuple[Scalar, ...], layout: _Layout, query: CompileRequest) -> bool:
    if not all(_matches(row[index], condition) for index, condition in layout.conditions):
        return False
    if query.time_range is None:
        return True
    day = _date_part(row[layout.time])
    return day is not None and query.time_range.start <= day < query.time_range.end


def _bucket(value: Scalar, grain: str) -> Scalar:
    day = _date_part(value)
    if day is None:
        return None
    if grain == "day":
        return day.isoformat()
    month = {"month": day.month, "quarter": 1 + 3 * ((day.month - 1) // 3), "year": 1}[grain]
    return day.replace(month=month, day=1).isoformat()


def _project(value: Scalar, column: FixtureColumn, dialect: str) -> Scalar:
    if dialect == "sqlite" and column.kind == "boolean" and isinstance(value, bool):
        return int(value)
    if dialect == "postgres" and column.kind == "timestamp" and isinstance(value, str):
        return datetime.fromisoformat(value).isoformat()
    return value


def _rounded_aggregate(numbers: list[int | float], aggregation: str) -> float:
    terms = [Fraction(value) for value in numbers]
    total = sum(terms, Fraction())
    divisor = len(terms) if aggregation == "avg" else 1
    if any(isinstance(value, float) for value in numbers):
        # A binary64 sum of at most eight terms has absolute rounding error bounded by
        # n * epsilon * sum(abs(x)); allow another operation for division in AVG.
        mass = sum(map(abs, terms), Fraction())
        error_bound = (len(terms) + 1) * Fraction(float_info.epsilon) * mass
        tolerance = Fraction(_FLOAT_TOLERANCE) * max(divisor, abs(total))
        if mass > float_info.max or error_bound > tolerance:
            msg = "Floating aggregation may overflow or lose more precision than the tolerance"
            raise ValidationError(msg)
    return float(total / divisor)


def _aggregate(aggregation: str, values: list[Scalar]) -> Scalar:
    present = [value for value in values if value is not None]
    if aggregation in {"count", "count_distinct"}:
        return len(present) if aggregation == "count" else len(set(present))
    if not present:
        return None
    if aggregation == "min":
        return min(present, key=_typed_key)
    if aggregation == "max":
        return max(present, key=_typed_key)
    numbers = [value for value in present if isinstance(value, int | float)]
    if aggregation == "sum" and all(isinstance(value, int) for value in numbers):
        return sum(numbers)
    return _rounded_aggregate(numbers, aggregation)


def _group_order(
    group: tuple[Scalar, ...], dialect: str
) -> tuple[tuple[bool, str, int | float, str], ...]:
    return tuple(
        ((v is None if dialect == "postgres" else v is not None), *_typed_key(v)) for v in group
    )


def evaluate(
    request: MetricVerificationRequest, metric: MetricCard, rows: FixtureRows
) -> QueryResult:
    """Evaluate population, grouping and aggregation from the requested revision and fixture."""
    validate_rows(request.profile, rows)
    layout = _layout(request, metric)
    query = request.query
    columns = request.profile.columns
    groups: defaultdict[tuple[Scalar, ...], list[Scalar]] = defaultdict(list)
    if not layout.groups and query.time_grain is None:
        groups[()] = []
    for row in rows:
        if _kept(row, layout, query):
            key = tuple(_project(row[i], columns[i], query.dialect) for i in layout.groups)
            if query.time_grain:
                key += (_bucket(row[layout.time], query.time_grain),)
            groups[key].append(row[layout.measure])
    names = [columns[i].name for i in layout.groups]
    if query.time_grain:
        names.append("time_bucket")
    result: list[list[Scalar]] = []
    for key in sorted(groups, key=lambda group: _group_order(group, query.dialect)):
        aggregate = _aggregate(metric.definition.measure.aggregation, groups[key])
        result.append([*key, _project(aggregate, columns[layout.measure], query.dialect)])
    return QueryResult(columns=[*names, "value"], rows=result)
