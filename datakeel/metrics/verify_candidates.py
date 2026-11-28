# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Generate legal, deterministic small tables from frozen contracts alone."""

from collections.abc import Iterator
from dataclasses import dataclass
from random import Random

from datakeel.core.metric_models import MetricDefinition, Scalar
from datakeel.core.metric_verify_models import FixtureRows, MetricVerificationRequest
from datakeel.metrics.verify_constraints import (
    conflicts,
    key_indices,
    validate_profile,
    validate_rows,
)
from datakeel.metrics.verify_pools import (
    column_pool,
    conditions,
    physical,
    predicate_hit,
    revisions,
    time_class,
)

type _Row = tuple[Scalar, ...]
type _Pools = tuple[tuple[Scalar, ...], ...]
type _Keys = tuple[tuple[int, ...], ...]
_SIZES = (1, 2, 4, 8)

__all__ = ["candidate_instances", "coverage_labels", "validate_rows"]


@dataclass(frozen=True)
class _Seeds:
    pools: _Pools
    anchors: tuple[_Row, ...]
    probes: tuple[_Row, ...]
    keys: _Keys


def _change(row: _Row, index: int, value: Scalar) -> _Row:
    return (*row[:index], value, *row[index + 1 :])


def _anchor(request: MetricVerificationRequest, metric: MetricDefinition, pools: _Pools) -> _Row:
    predicates = conditions(request, metric)
    interval = request.query.time_range
    row: list[Scalar] = []
    for column, pool in zip(request.profile.columns, pools, strict=True):
        checks = [p for p in predicates if physical(p.column) == column.name]
        is_time = column.name == physical(metric.time.column)
        choices = (
            value
            for value in pool
            if all(predicate_hit(p, value) for p in checks)
            and (not is_time or not interval or time_class(value, interval) in {"start", "inside"})
        )
        row.append(next(choices, pool[0]))
    return tuple(row)


def _measure_probes(row: _Row, index: int, pool: tuple[Scalar, ...]) -> Iterator[_Row]:
    if None in pool:
        yield _change(row, index, None)
    for cell in pool:
        if cell is not None and cell != row[index]:
            yield _change(row, index, cell)
            break


def _obligations(
    request: MetricVerificationRequest, metric: MetricDefinition, anchor: _Row, pools: _Pools
) -> Iterator[_Row]:
    columns = [col.name for col in request.profile.columns]
    predicates = conditions(request, metric)
    for index, pool in enumerate(pools):
        if columns[index] == physical(metric.measure.column):
            yield from _measure_probes(anchor, index, pool)
        for condition in (p for p in predicates if physical(p.column) == columns[index]):
            desired = not predicate_hit(condition, anchor[index])
            for cell in pool:
                if predicate_hit(condition, cell) == desired:
                    yield _change(anchor, index, cell)
                    break
        interval = request.query.time_range
        if interval and request.profile.columns[index].kind in {"date", "timestamp"}:
            found: set[str] = set()
            for cell in pool:
                position = time_class(cell, interval)
                if position not in found:
                    found.add(position)
                    yield _change(anchor, index, cell)
    for index, pool in enumerate(pools):
        yield from (_change(anchor, index, value) for value in pool[:2])


def _seeds(request: MetricVerificationRequest) -> _Seeds:
    validate_profile(request.profile)
    pools = tuple(column_pool(request, column) for column in request.profile.columns)
    metrics = revisions(request)
    anchors = tuple(_anchor(request, metric, pools) for metric in metrics)
    probes = dict.fromkeys(
        row
        for metric, anchor in zip(metrics, anchors, strict=True)
        for row in _obligations(request, metric, anchor, pools)
    )
    return _Seeds(pools, anchors, tuple(probes), key_indices(request.profile))


def _repair(row: _Row, prior: FixtureRows, seeds: _Seeds) -> _Row | None:
    for offset, key in enumerate(seeds.keys):
        if conflicts(row, prior, key):
            variants = (_change(row, index, value) for index in key for value in seeds.pools[index])
            options = (
                variant
                for variant in variants
                if not any(conflicts(variant, prior, k) for k in seeds.keys[: offset + 1])
            )
            repaired = next(options, None)
            if repaired is None:
                return None
            row = repaired
    return row


def _legal_table(rows: FixtureRows, seeds: _Seeds, cap: int) -> FixtureRows:
    table: FixtureRows = ()
    for row in rows[:cap]:
        repaired = _repair(row, table, seeds)
        if repaired is not None:
            table += (repaired,)
    return table


def _tables(seeds: _Seeds, request: MetricVerificationRequest) -> Iterator[FixtureRows]:
    anchor = seeds.anchors[0]
    yield ()
    yield (anchor,)
    yield (anchor, anchor)
    mix = (anchor, *seeds.probes, *seeds.anchors)
    for size in _SIZES[2:]:
        yield tuple(mix[i % len(mix)] for i in range(size))
    for row in (*seeds.anchors, *seeds.probes):
        yield (row,)
    for row in seeds.probes:
        yield (anchor, row)
    rng = Random(request.seed)  # noqa: S311  # Reproducible local test data.
    for attempt in range(request.max_instances * len(_SIZES)):
        size = _SIZES[attempt % len(_SIZES)]
        yield tuple(tuple(rng.choice(pool) for pool in seeds.pools) for _ in range(size))


def candidate_instances(request: MetricVerificationRequest) -> Iterator[FixtureRows]:
    """Yield distinct legal instances, starting with zero, one, two, four and eight rows."""
    seeds = _seeds(request)
    seen: set[FixtureRows] = set()
    for rows in _tables(seeds, request):
        legal = _legal_table(rows, seeds, request.max_rows)
        if legal not in seen:
            seen.add(legal)
            yield legal
            if len(seen) == request.max_instances:
                break


def coverage_labels(request: MetricVerificationRequest, rows: FixtureRows) -> set[str]:
    """Report observed row, measure, predicate and interval conditions from an actual fixture."""
    labels = {f"row_count:{len(rows)}"}
    if len(set(rows)) < len(rows):
        labels.add("duplicate_rows")
    names = [column.name for column in request.profile.columns]
    for metric in revisions(request):
        scope = f"{metric.id}@{metric.version}"
        values = [r[names.index(physical(metric.measure.column))] for r in rows]
        for value in values:
            labels.add(f"{scope}:measure:{'null' if value is None else 'present'}")
        non_null = [value for value in values if value is not None]
        if len(set(non_null)) < len(non_null):
            labels.add(f"{scope}:measure:duplicate")
        for index, predicate in enumerate(conditions(request, metric)):
            for row in rows:
                passed = predicate_hit(predicate, row[names.index(physical(predicate.column))])
                labels.add(f"{scope}:predicate:{index}:{'pass' if passed else 'reject'}")
        if interval := request.query.time_range:
            for row in rows:
                cell = row[names.index(physical(metric.time.column))]
                labels.add(f"{scope}:time:{time_class(cell, interval)}")
    return labels
