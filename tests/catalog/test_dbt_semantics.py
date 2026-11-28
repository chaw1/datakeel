# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Keep unsupported dbt semantics as editable drafts without changing their meaning."""

from pathlib import Path

import pytest
from pydantic import JsonValue

from datakeel.catalog.importers.dbt import prepare_dbt
from datakeel.core.errors import ValidationError
from datakeel.core.metadata_imports import DbtImportRequest, MetricDraft
from datakeel.core.models import JsonDocument


def _time_dimension(time_grain: str = "day", **fields: JsonValue) -> dict[str, JsonValue]:
    return {
        "name": "ordered_at",
        "type": "time",
        "type_params": {"time_granularity": time_grain},
        **fields,
    }


def _measure(**fields: JsonValue) -> dict[str, JsonValue]:
    return {"name": "revenue", "expr": "amount", "agg": "sum", **fields}


def _request(
    metric_changes: dict[str, JsonValue] | None = None,
    semantic_changes: dict[str, JsonValue] | None = None,
) -> DbtImportRequest:
    metric: dict[str, JsonValue] = {
        "unique_id": "metric.shop.revenue",
        "name": "Revenue",
        "resource_type": "metric",
        "type": "simple",
        "type_params": {"measure": {"name": "revenue"}},
        **(metric_changes or {}),
    }
    semantic: dict[str, JsonValue] = {
        "unique_id": "semantic_model.shop.orders",
        "name": "Orders",
        "resource_type": "semantic_model",
        "config": {"meta": {"owner": "Finance"}},
        "depends_on": {"nodes": ["model.shop.orders"]},
        "defaults": {"agg_time_dimension": "ordered_at"},
        "measures": [_measure()],
        "dimensions": [_time_dimension()],
        **(semantic_changes or {}),
    }
    return DbtImportRequest(
        source_id="shop",
        catalog=JsonDocument({}),
        manifest=JsonDocument(
            {
                "metadata": {
                    "dbt_schema_version": "https://schemas.getdbt.com/dbt/manifest/v12.json"
                },
                "nodes": {
                    "model.shop.orders": {
                        "unique_id": "model.shop.orders",
                        "name": "orders",
                        "resource_type": "model",
                        "columns": {
                            "amount": {"name": "amount"},
                            "ordered_at": {"name": "ordered_at"},
                        },
                    }
                },
                "semantic_models": {"semantic_model.shop.orders": semantic},
                "metrics": {"metric.shop.revenue": metric},
            }
        ),
    )


def _metric(request: DbtImportRequest, reason: str | None = None) -> MetricDraft:
    batch = prepare_dbt(request)
    draft = next(
        MetricDraft.model_validate(item.properties.root)
        for item in batch.snapshot.objects
        if item.asset_ref.asset_type == "metric_draft" and item.name == "Revenue"
    )
    if reason is None:
        assert batch.notes == ()
    else:
        (note,) = batch.notes
        prefix = f"dbt metric {draft.unique_id} [{reason}] "
        assert note.startswith(prefix)
        assert note.removeprefix(prefix).strip()
    return draft


@pytest.mark.parametrize(
    ("measure", "fingerprint"),
    [
        ("revenue", "52baddfa21d0d7a948c2cfe6ea5a308a45d77d3f57898727d6e72a4a053dd53f"),
        (
            {"name": "revenue"},
            "cc9eb523f18e0dada0c22be927b726c21cf330f2a51dd738bba8bea23e461948",
        ),
    ],
)
def test_simple_metric_when_supported_retains_raw_and_explicit_time_grain(
    measure: JsonValue,
    fingerprint: str,
) -> None:
    """Map both documented simple-measure reference forms without activating either draft."""
    request = _request({"type_params": {"measure": measure}})
    draft = _metric(request)
    assert draft.status == "draft"
    assert draft.definition is not None
    assert draft.definition.model_dump(mode="json") == {
        "id": "metric.shop.revenue",
        "name": "Revenue",
        "synonyms": [],
        "description": "",
        "owner": "Finance",
        "version": 1,
        "measure": {
            "table": "shop/main/orders",
            "column": "shop/main/orders/amount",
            "aggregation": "sum",
        },
        "filters": [],
        "time": {"column": "shop/main/orders/ordered_at", "granularity": "day"},
        "dimensions": [],
        "caveats": [],
        "number_format": "number",
    }
    assert draft.source_fingerprint == fingerprint
    assert draft.raw.root["type_params"] == {"measure": measure}


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"type": "ratio"}, "unsupported_metric_type"),
        ({"filter": {"where_sql_template": "amount > 0"}}, "unsupported_filter"),
        ({"type_params": None}, "unresolved_measure"),
        ({"type_params": {}}, "unresolved_measure"),
        ({"type_params": {"measure": None}}, "unresolved_measure"),
        ({"type_params": {"measure": {"name": "profit"}}}, "unresolved_measure"),
        ({"type_params": {"measure": {}}}, "unresolved_measure"),
        (
            {"type_params": {"measure": {"name": "revenue", "filter": "amount > 0"}}},
            "unsupported_filter",
        ),
        (
            {"type_params": {"measure": {"name": "revenue", "join_to_timespine": True}}},
            "time_spine",
        ),
        (
            {"type_params": {"measure": {"name": "revenue", "fill_nulls_with": 0}}},
            "unsupported_null_fill",
        ),
    ],
)
def test_metric_when_meaning_cannot_be_mapped_retains_unresolved_draft(
    changes: dict[str, JsonValue],
    reason: str,
) -> None:
    """Never erase filters, ratios, time-spine behavior, or filling rules during conversion."""
    draft = _metric(_request(changes), reason)
    assert draft.definition is None
    assert all(draft.raw.root[key] == value for key, value in changes.items())


def test_ratio_draft_when_diagnosed_retains_original_identity_and_source_fingerprint() -> None:
    """A compatibility explanation preserves the exact evidence used for approval provenance."""
    request = _request({"type": "ratio"})
    batch = prepare_dbt(request)
    metrics = request.manifest.root["metrics"]
    assert isinstance(metrics, dict)
    item = next(obj for obj in batch.snapshot.objects if obj.name == "Revenue")
    draft = MetricDraft.model_validate(item.properties.root)
    assert item.asset_ref.asset_id == "shop/dbt-draft/metric.shop.revenue"
    assert draft.raw.root == metrics["metric.shop.revenue"]
    assert draft.source_fingerprint == (
        "033cc370584603eb0c00229692e72f791931700ea0484ca8c534df2a8a41d959"
    )


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"config": {}}, "missing_owner"),
        ({"defaults": {}}, "missing_time_field"),
        ({"dimensions": []}, "missing_time_field"),
        ({"dimensions": [{"name": "ordered_at", "type": "categorical"}]}, "unsupported_time_field"),
        (
            {"dimensions": [_time_dimension(type_params={})]},
            "unsupported_time_field",
        ),
        (
            {"dimensions": [_time_dimension(time_grain="hour")]},
            "unsupported_time_field",
        ),
        (
            {"dimensions": [_time_dimension(type_params={"time_granularity": ["day"]})]},
            "unsupported_time_field",
        ),
        (
            {"dimensions": [_time_dimension(), _time_dimension()]},
            "unsupported_time_field",
        ),
        ({"dimensions": [_time_dimension(expr="date(ordered_at)")]}, "non_column_expression"),
        ({"dimensions": [_time_dimension(expr="CURRENT_TIMESTAMP")]}, "non_column_expression"),
        ({"dimensions": [_time_dimension(expr=1)]}, "non_column_expression"),
        ({"dimensions": [_time_dimension(expr="unimported_day")]}, "missing_physical_column"),
        ({"measures": [_measure(expr="unimported_amount")]}, "missing_physical_column"),
        ({"measures": [_measure(expr="amount$usd")]}, "missing_physical_column"),
        ({"measures": [_measure(expr=None)]}, "missing_physical_column"),
        ({"measures": [_measure(expr="amount * 2")]}, "non_column_expression"),
        ({"measures": [_measure(expr=1)]}, "non_column_expression"),
        ({"measures": [_measure(agg="median")]}, "unsupported_aggregation"),
        ({"measures": [_measure(agg_params={"percentile": 0.5})]}, "unsupported_aggregation"),
        (
            {"measures": [_measure(non_additive_dimension={"name": "ordered_at"})]},
            "non_additive",
        ),
        ({"depends_on": {"nodes": ["model.shop.missing"]}}, "unresolved_table"),
    ],
)
def test_semantic_model_when_context_is_incomplete_needs_human_definition(
    changes: dict[str, JsonValue],
    reason: str,
) -> None:
    """Reject guessed owners, fields, time grains, unsupported aggregates, and missing models."""
    draft = _metric(_request(semantic_changes=changes), reason)
    assert draft.definition is None
    assert draft.status == "draft"


def test_semantic_model_when_measure_name_is_ambiguous_needs_human_definition() -> None:
    """Require an unambiguous measure origin rather than relying on manifest ordering."""
    request = _request(
        semantic_changes={
            "measures": [
                {"name": "revenue", "expr": "amount", "agg": "sum"},
                {"name": "revenue", "expr": "amount", "agg": "avg"},
            ]
        }
    )
    assert _metric(request, "ambiguous_measure").definition is None


def test_semantic_model_when_two_tables_resolve_keeps_metric_as_draft() -> None:
    """Explain a multi-table binding even when both physical models carry the same fields."""
    request = _request(
        semantic_changes={"depends_on": {"nodes": ["model.shop.orders", "model.shop.invoices"]}}
    )
    nodes = request.manifest.root["nodes"]
    assert isinstance(nodes, dict)
    orders = nodes["model.shop.orders"]
    assert isinstance(orders, dict)
    nodes["model.shop.invoices"] = {
        **orders,
        "unique_id": "model.shop.invoices",
        "name": "invoices",
    }
    assert _metric(request, "ambiguous_table").definition is None


def test_semantic_model_when_time_grain_is_month_preserves_native_grain() -> None:
    """Do not silently downsample a semantic model's explicit time precision."""
    request = _request(
        semantic_changes={
            "dimensions": [
                {"name": "ordered_at", "type": "time", "type_params": {"time_granularity": "month"}}
            ]
        }
    )
    definition = _metric(request).definition
    assert definition is not None
    assert definition.time.granularity == "month"


def test_metric_with_unusual_physical_column_name_preserves_exact_binding() -> None:
    """An exact registered field match still converts for a nonstandard warehouse identifier."""
    request = _request(semantic_changes={"measures": [_measure(expr="Order Amount (USD)")]})
    nodes = request.manifest.root["nodes"]
    assert isinstance(nodes, dict)
    model = nodes["model.shop.orders"]
    assert isinstance(model, dict)
    columns = model["columns"]
    assert isinstance(columns, dict)
    columns["Order Amount (USD)"] = {"name": "Order Amount (USD)"}
    definition = _metric(request).definition
    assert definition is not None
    assert definition.measure.column == "shop/main/orders/Order%20Amount%20%28USD%29"


def test_semantic_model_when_collection_malformed_reports_error() -> None:
    """A malformed semantic collection cannot silently disappear from an import."""
    request = _request()
    request.manifest.root["semantic_models"] = []
    with pytest.raises(ValidationError, match="semantic_models must be an object"):
        prepare_dbt(request)


def test_real_semantics_when_measure_changes_invalidates_metric_source_fingerprint() -> None:
    """Bind approval provenance to the referenced semantic model, not just its measure name."""
    fixtures = Path(__file__).parents[1] / "fixtures" / "dbt"
    request = DbtImportRequest(
        source_id="shop",
        manifest=JsonDocument.model_validate_json((fixtures / "manifest.json").read_text()),
        catalog=JsonDocument.model_validate_json((fixtures / "catalog.json").read_text()),
    )
    before = _real_metric(request)
    semantic_models = request.manifest.root["semantic_models"]
    assert isinstance(semantic_models, dict)
    semantic = semantic_models["semantic_model.p22_shop.order_semantics"]
    assert isinstance(semantic, dict)
    measures = semantic["measures"]
    assert isinstance(measures, list)
    measure = measures[0]
    assert isinstance(measure, dict)
    measure["expr"] = "order_id"
    after = _real_metric(request)
    assert before.raw == after.raw
    assert before.definition != after.definition
    assert before.source_fingerprint
    assert before.source_fingerprint != after.source_fingerprint


def _real_metric(request: DbtImportRequest) -> MetricDraft:
    return next(
        MetricDraft.model_validate(item.properties.root)
        for item in prepare_dbt(request).snapshot.objects
        if item.asset_ref.asset_type == "metric_draft" and item.name == "total_revenue"
    )


def test_semantics_when_manifest_order_changes_keeps_source_fingerprint() -> None:
    """Canonicalize resource enumeration so equivalent artifacts preserve an approval."""
    request = _request()
    semantic_models = request.manifest.root["semantic_models"]
    assert isinstance(semantic_models, dict)
    semantic = semantic_models["semantic_model.shop.orders"]
    assert isinstance(semantic, dict)
    semantic_models["semantic_model.shop.other"] = {
        **semantic,
        "unique_id": "semantic_model.shop.other",
        "name": "Other",
        "measures": [],
    }
    before = _metric(request)
    reordered_manifest = dict(reversed(tuple(request.manifest.root.items())))
    reordered_manifest["semantic_models"] = dict(reversed(tuple(semantic_models.items())))
    reversed_request = request.model_copy(update={"manifest": JsonDocument(reordered_manifest)})
    assert _metric(reversed_request).source_fingerprint == before.source_fingerprint
