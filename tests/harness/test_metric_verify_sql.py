# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Admit deterministic, native metric SQL for witness execution and replay."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

import pytest

from datakeel.core.metric_models import CompileRequest
from datakeel.harness.metric_verify_sql import checked_query
from datakeel.metrics.compiler import compile_metric
from tests.harness.test_metric_verify_mutants import verification_request

if TYPE_CHECKING:
    from datakeel.core.metric_models import CompiledQuery
    from datakeel.core.metric_verify_models import MetricVerificationRequest


def _case(
    *, ordered: bool = True, dialect: Literal["sqlite", "postgres"] = "sqlite"
) -> tuple[CompiledQuery, MetricVerificationRequest]:
    request = verification_request().model_copy(
        update={
            "ordered": ordered,
            "query": CompileRequest(dialect=dialect, group_by=["region"]),
        }
    )
    return compile_metric(request.metric, list(request.dimensions), request.query), request


@pytest.mark.parametrize(
    "projection",
    ['"region", COUNT(*)', '"region" + COUNT(*)', '"id", COUNT(*)'],
)
def test_bare_columns_in_aggregate_return_unresolved_sql(projection: str) -> None:
    """A native bare-column value can depend on which source row the engine happens to pick."""
    query, request = _case(ordered=False)
    sql = 'SELECT fields FROM "main"."events"'.replace("fields", projection)
    with pytest.raises(ValueError, match="Bare column"):
        checked_query(query.model_copy(update={"sql": sql}), request)


@pytest.mark.parametrize(
    "order",
    ["", ' ORDER BY "region"', ' ORDER BY "id", MIN("amount")'],
)
def test_ordered_groups_require_a_total_sort_order(order: str) -> None:
    """Every group must have a deterministic position under an ordered result contract."""
    query, request = _case()
    sql = 'SELECT "region", MIN("amount") FROM "main"."events" GROUP BY "id", "region"SORT'.replace(
        "SORT", order
    )
    with pytest.raises(ValueError, match="deterministic order"):
        checked_query(query.model_copy(update={"sql": sql}), request)
    assert (
        checked_query(
            query.model_copy(update={"sql": sql}), request.model_copy(update={"ordered": False})
        ).sql
        == sql
    )


@pytest.mark.parametrize("order", ['"region" DESC', "1 DESC", '"display" ASC'])
def test_ordered_groups_accept_reverse_ordinals_and_unambiguous_output_names(order: str) -> None:
    """A fully specified reverse order can be refuted by the independent ordered comparison."""
    query, request = _case()
    sql = (
        'SELECT "region" AS "display", SUM("amount") AS "value" FROM "main"."events" '
        'GROUP BY "region" ORDER BY sort_key'
    ).replace("sort_key", order)
    assert checked_query(query.model_copy(update={"sql": sql}), request).sql == sql


@pytest.mark.parametrize("dialect", ["sqlite", "postgres"])
@pytest.mark.parametrize("grain", ["day", "month", "quarter", "year"])
def test_calendar_expressions_are_full_group_and_sort_keys(
    dialect: Literal["sqlite", "postgres"],
    grain: str,
) -> None:
    """Both dialects preserve complete calendar grouping expressions and native binds."""
    query, request = _case(dialect=dialect)
    case = request.model_copy(
        update={"query": request.query.model_copy(update={"time_grain": grain})}
    )
    query = compile_metric(case.metric, list(case.dimensions), case.query)
    assert checked_query(query, case).parameters == query.parameters


def test_native_round_trip_rejects_unapproved_operator_rewrites() -> None:
    """Do not replay a captured operator as a different native expression."""
    query, request = _case(ordered=False)
    sql = 'SELECT SUM("amount") == COUNT(*) FROM "main"."events"'
    with pytest.raises(ValueError, match="would change"):
        checked_query(query.model_copy(update={"sql": sql}), request)
