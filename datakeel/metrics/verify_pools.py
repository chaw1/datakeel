# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Seed per-column fixture domains from the approved request and its revisions."""

import math
from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from urllib.parse import unquote

from datakeel.core.metric_models import MetricDefinition, MetricFilter, Scalar, TimeRange
from datakeel.core.metric_verify_models import FixtureColumn, MetricVerificationRequest
from datakeel.metrics.verify_constraints import valid_value

_KEY_CAPACITY = 8
_DEFAULT_DATES = (date(2024, 3, 31), date(2024, 4, 1), date(2025, 1, 1))


def physical(identity: str) -> str:
    """Decode the last registered identity segment to the physical column name."""
    return unquote(identity.rsplit("/", 1)[-1])


def revisions(request: MetricVerificationRequest) -> tuple[MetricDefinition, ...]:
    """Include both approved reference and candidate definitions in the same corpus."""
    metrics = (request.metric.definition,)
    return (*metrics, request.reference_metric.definition) if request.reference_metric else metrics


def conditions(request: MetricVerificationRequest, metric: MetricDefinition) -> list[MetricFilter]:
    """Collect the column-local comparisons used to target admissible rows."""
    columns = {dim.id: dim.column for dim in request.dimensions}
    slices = [
        MetricFilter(column=columns[item.dimension_id], value=item.value)
        for item in request.query.slices
        if item.dimension_id in columns
    ]
    return [*metric.filters, *request.query.filters, *slices]


def predicate_hit(condition: MetricFilter, cell: Scalar) -> bool:
    """Classify a generated value for search feedback on compatible typed literals."""
    literal = condition.value
    if isinstance(literal, list):
        return cell is not None and cell in literal
    if literal is None:
        return (condition.op == "eq" and cell is None) or (
            condition.op == "ne" and cell is not None
        )
    if cell is None:
        return False
    if condition.op == "eq":
        return cell == literal
    if condition.op == "ne":
        return cell != literal
    return _ordered_hit(condition.op, cell, literal)


def _ordered_hit(op: str, cell: Scalar, literal: Scalar) -> bool:
    if isinstance(cell, (int, float)) and isinstance(literal, (int, float)):
        return cell >= literal if op == "gte" else cell <= literal
    if isinstance(cell, str) and isinstance(literal, str):
        return cell >= literal if op == "gte" else cell <= literal
    return False


def time_class(value: Scalar, interval: TimeRange) -> str:
    """Name a temporal position, preserving exact upper/lower midnight hits."""
    if value is None:
        return "null"
    if not isinstance(value, str):
        return "other"
    stamp = value.removesuffix(" 00:00:00")
    start, end = interval.start.isoformat(), interval.end.isoformat()
    if stamp in {start, end}:
        return "start" if stamp == start else "end"
    if start < stamp < end:
        return "inside"
    return "before" if stamp < start else "after"


def _temporal_neighbors(stamp: datetime, kind: str) -> Iterator[str]:
    unit = timedelta(days=1) if kind == "date" else timedelta(seconds=1)
    for delta in (0, -1, 1, *range(2, _KEY_CAPACITY)):
        try:
            value = stamp + delta * unit
        except OverflowError:
            continue
        if kind == "date":
            yield value.date().isoformat()
        else:
            yield value.replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")


def _date_values(kind: str, interval: TimeRange | None, literals: list[Scalar]) -> Iterator[str]:
    days = (interval.start, interval.end, *_DEFAULT_DATES) if interval else _DEFAULT_DATES
    for day in days:
        yield from _temporal_neighbors(datetime.combine(day, time.min, UTC), kind)
    for value in literals:
        if isinstance(value, str):
            try:
                parsed = datetime.fromisoformat(value)
            except ValueError:
                continue
            if parsed.tzinfo is None:
                yield from _temporal_neighbors(parsed.replace(tzinfo=UTC), kind)


def _numeric_values(col: FixtureColumn, literals: list[Scalar]) -> Iterator[int | float]:
    # Start with distinct nonzero values so wrong aggregates can disagree on a populated baseline.
    numbers = [n for n in (*literals, col.minimum, col.maximum) if isinstance(n, (int, float))]
    for seed in (1, 2, *numbers, 0, -1):
        if col.kind == "integer":
            yield math.floor(seed)
            yield math.ceil(seed)
        else:
            yield float(seed)
    for seed in (1, *numbers):
        for offset in range(1, _KEY_CAPACITY + 1):
            if col.kind == "integer":
                yield math.ceil(seed) + offset
                yield math.floor(seed) - offset
            else:
                yield float(seed + offset)
                yield float(seed - offset)
        if col.kind == "real":
            yield math.nextafter(float(seed), math.inf)
            yield math.nextafter(float(seed), -math.inf)


def _literal_values(request: MetricVerificationRequest, name: str) -> list[Scalar]:
    values: list[Scalar] = []
    for metric in revisions(request):
        for condition in conditions(request, metric):
            if physical(condition.column) == name:
                literal = condition.value
                values.extend(literal if isinstance(literal, list) else [literal])
    for dim in request.dimensions:
        if physical(dim.column) == name:
            values.extend(dim.values)
    return values


def column_pool(request: MetricVerificationRequest, column: FixtureColumn) -> tuple[Scalar, ...]:
    """Return two base values, NULL when legal, literal seeds and legal neighbors."""
    literals = _literal_values(request, column.name)
    values: list[Scalar] = []
    if column.kind in {"date", "timestamp"}:
        values.extend(_date_values(column.kind, request.query.time_range, literals))
    elif column.kind == "boolean":
        values.extend((False, True))
    elif column.kind == "text":
        values.extend([*literals, "a", "b", "", *(f"v{i}" for i in range(_KEY_CAPACITY))])
    else:
        values.extend(_numeric_values(column, literals))
    if column.name not in request.profile.primary_key:
        values.append(None)
    pool = tuple(dict.fromkeys(value for value in values if valid_value(column, value)))
    if not pool:
        msg = f"No candidate satisfies the declared domain of {column.name}"
        raise ValueError(msg)
    return pool
