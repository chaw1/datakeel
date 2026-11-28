# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Check deterministic search, meaningful predicate coverage and fixture legality."""

from datetime import date

import pytest

from datakeel.core.metric_models import (
    CompileRequest,
    DimensionSlice,
    MetricCard,
    MetricFilter,
    SemanticLayer,
    TimeRange,
)
from datakeel.core.metric_verify_models import (
    FixtureColumn,
    FixtureProfile,
    FixtureRows,
    MetricVerificationRequest,
)
from datakeel.metrics.verify_candidates import candidate_instances, coverage_labels, validate_rows
from datakeel.metrics.verify_pools import column_pool


def _request(layer: SemanticLayer) -> MetricVerificationRequest:
    metric = layer.metrics[0].model_copy(
        update={"filters": [MetricFilter(column="test/main/orders/status", value="approved")]}
    )
    return MetricVerificationRequest(
        metric=MetricCard(definition=metric),
        query=CompileRequest(
            slices=[DimensionSlice(dimension_id="region", value="华北")],
            time_range=TimeRange(start=date(2024, 2, 29), end=date(2024, 3, 2)),
        ),
        dimensions=tuple(layer.dimensions),
        profile=FixtureProfile(
            columns=(
                FixtureColumn(name="amount", kind="integer"),
                FixtureColumn(name="region", kind="text"),
                FixtureColumn(name="date", kind="date"),
                FixtureColumn(name="status", kind="text"),
                FixtureColumn(name="posted", kind="timestamp"),
            )
        ),
    )


def test_candidates_progress_budget_and_reproducibility(layer: SemanticLayer) -> None:
    """Generate the same prefixed corpus, then vary the seeded tail within both caps."""
    request = _request(layer)
    corpus = list(candidate_instances(request))
    assert [len(rows) for rows in corpus[:5]] == [0, 1, 2, 4, 8]
    assert len(corpus) == len(set(corpus)) == 64
    assert max(map(len, corpus)) == 8
    assert list(candidate_instances(request)) == corpus
    assert list(candidate_instances(request.model_copy(update={"seed": 91}))) != corpus
    capped = request.model_copy(update={"max_rows": 3, "max_instances": 7})
    small = list(candidate_instances(capped))
    assert len(small) == 7
    assert max(map(len, small)) <= 3


def test_pools_cover_real_filter_slice_calendar_and_duplicate_obligations(
    layer: SemanticLayer,
) -> None:
    """Reach passing rows, isolated rejected predicates and both sides of a leap-day boundary."""
    request = _request(layer)
    corpus = list(candidate_instances(request))
    labels = {label for instance in corpus for label in coverage_labels(request, instance)}
    assert labels >= {
        "duplicate_rows",
        "revenue@1:measure:null",
        "revenue@1:measure:present",
        "revenue@1:measure:duplicate",
        "revenue@1:predicate:0:pass",
        "revenue@1:predicate:0:reject",
        "revenue@1:predicate:1:pass",
        "revenue@1:predicate:1:reject",
        *(f"revenue@1:time:{pos}" for pos in ("before", "start", "inside", "end", "after", "null")),
    }
    rows = {row for instance in corpus for row in instance}
    assert (1, "华北", "2024-02-29", "approved", "2024-02-29 00:00:00") in rows
    assert any(
        row[0] and row[1:3] == ("华北", "2024-02-29") and row[3] != "approved" for row in rows
    )
    assert set(column_pool(request, request.profile.columns[-1])) >= {
        "2024-02-28 23:59:59",
        "2024-02-29 00:00:00",
        "2024-02-29 00:00:01",
        "2024-03-01 23:59:59",
        "2024-03-02 00:00:00",
        "2024-03-02 00:00:01",
    }


def test_historical_revision_contributes_qualifying_rows(layer: SemanticLayer) -> None:
    """Seed both revision populations even when a rare pair of literals changes."""
    request = _request(layer)
    before = request.metric.definition.model_copy(
        update={
            "version": 2,
            "filters": [MetricFilter(column="test/main/orders/status", value="old")],
        }
    )
    request = request.model_copy(update={"reference_metric": MetricCard(definition=before)})
    rows = {r for t in candidate_instances(request) for r in t}
    assert {"approved", "old"} <= {r[3] for r in rows if r[1:3] == ("华北", "2024-02-29")}


def test_unique_and_check_constraints_survive_generation(layer: SemanticLayer) -> None:
    """Repair key collisions while retaining the requested non-key duplicate measures."""
    request = _request(layer)
    profile = FixtureProfile(
        columns=(
            FixtureColumn(name="amount", kind="integer", minimum=30, maximum=31),
            *request.profile.columns[1:],
            FixtureColumn(name="id", kind="integer", nullable=False),
            FixtureColumn(name="zone", kind="text", unique=True),
        ),
        primary_key=("id", "status"),
        unique_keys=(("id", "posted"),),
    )
    corpus = list(candidate_instances(request.model_copy(update={"profile": profile})))
    for rows in corpus:
        validate_rows(profile, rows)
        assert all(row[0] in {None, 30, 31} for row in rows)
    assert [len(rows) for rows in corpus[:5]] == [0, 1, 2, 4, 8]
    assert corpus[2][0][0] == corpus[2][1][0]


@pytest.mark.parametrize(
    "rows",
    [
        ((1,),),
        ((None, 1.0, "a"),),
        ((1, 1.5, "a"), (1, 1.5, "b")),
        ((1, 1.0, "a"), (2, 1.0, "a")),
        ((1, 8.0, "a"),),
        ((1, 1, "a"),),
        ((True, 1.0, "a"),),
        ((2**31, 1.0, "a"),),
        ((1, float("inf"), "a"),),
    ],
)
def test_validate_rows_rejects_illegal_replay_data(rows: FixtureRows) -> None:
    """Reject wrong shape, key collisions, out-of-domain values and implicit coercions."""
    profile = FixtureProfile(
        columns=(
            FixtureColumn(name="id", kind="integer"),
            FixtureColumn(name="price", kind="real", minimum=0.0, maximum=2.0),
            FixtureColumn(name="code", kind="text", unique=True),
        ),
        primary_key=("id", "price"),
    )
    with pytest.raises(ValueError, match="Fixture"):
        validate_rows(profile, rows)


def test_null_unique_keys_and_temporal_wire_formats() -> None:
    """Accept SQL NULL-distinct composite uniqueness and canonical date/timestamp text."""
    profile = FixtureProfile(
        columns=(
            FixtureColumn(name="date", kind="date"),
            FixtureColumn(name="ts", kind="timestamp"),
        ),
        unique_keys=(("date", "ts"),),
    )
    validate_rows(profile, ((None, "2024-02-29 23:59:59"),) * 2)
    for row in (("20240229", None), ("2024-02-29", "2024-02-29T14:30:00")):
        with pytest.raises(ValueError, match="Fixture value"):
            validate_rows(profile, (row,))


def test_unsupported_or_empty_domains_never_emit_empty_control(layer: SemanticLayer) -> None:
    """Reject unusable profiles before emitting a misleading zero-row pass."""
    request = _request(layer)
    invalid = [
        request.profile.model_copy(update={"unsupported_constraints": ("foreign key",)}),
        request.profile.model_copy(update={"unique_keys": (("undeclared",),)}),
        FixtureProfile(columns=(FixtureColumn(name="c", kind="text", minimum=1),)),
        FixtureProfile(
            columns=(FixtureColumn(name="c", kind="integer", nullable=False, minimum=2**33),)
        ),
    ]
    for profile in invalid:
        with pytest.raises(ValueError, match=r"constraint|key|bounds|candidate"):
            next(candidate_instances(request.model_copy(update={"profile": profile})))


def test_constrained_numeric_pools_seed_literal_neighbors_and_overlapping_filters(
    layer: SemanticLayer,
) -> None:
    """Generate qualifying and rejected values around bounds outside the base pool."""
    request = _request(layer)
    query = CompileRequest(
        filters=[
            MetricFilter(column="test/main/orders/amount", op="gte", value=40),
            MetricFilter(column="test/main/orders/amount", op="lte", value=42),
        ]
    )
    request = request.model_copy(update={"query": query})
    pool = column_pool(request, request.profile.columns[0])
    assert set(pool) >= {None, 39, 40, 41, 42, 43}
    assert list(candidate_instances(request))[1][0][0] in {40, 41, 42}


def test_boolean_pool_preserves_types_and_nullability(layer: SemanticLayer) -> None:
    """Use both boolean values in filters and dimensions without treating integers as booleans."""
    request = _request(layer)
    flag = FixtureColumn(name="approved", kind="boolean")
    profile = FixtureProfile(columns=(flag,))
    pool = column_pool(request, flag)
    assert len(pool) == 3
    assert pool[0] is False
    assert pool[1] is True
    assert pool[2] is None
    for candidate in pool:
        validate_rows(profile, ((candidate,),))
    for numeric in (0, 1, 1.0):
        with pytest.raises(ValueError, match="Fixture value"):
            validate_rows(profile, ((numeric,),))
    required = flag.model_copy(update={"nullable": False})
    assert None not in column_pool(request, required)
