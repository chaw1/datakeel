# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Retain dbt semantic resources as drafts, deriving only provably simple definitions."""

from pydantic import Field, JsonValue

from datakeel.catalog.importers.dbt_diagnostics import MAX_METRIC_NOTES, MetricIssue
from datakeel.catalog.importers.dbt_models import ArtifactModel, DbtNode, stable_resource
from datakeel.catalog.importers.dbt_objects import resource_owner
from datakeel.core.catalog_canonical import document_hash
from datakeel.core.catalog_identity import catalog_id, catalog_segments
from datakeel.core.catalog_models import CatalogObject
from datakeel.core.errors import ValidationError
from datakeel.core.metadata_imports import DbtImportRequest, MetricDraft
from datakeel.core.metric_models import Measure, MetricDefinition, MetricTime
from datakeel.core.models import AssetRef, BoundaryModel, JsonDocument

_AGGREGATIONS: frozenset[str] = frozenset({"sum", "count", "avg", "min", "max", "count_distinct"})
_SQL_VALUES = frozenset(
    {"true", "false", "null", "current_date", "current_time", "current_timestamp"}
)


class DbtMeasure(ArtifactModel):
    """Read one dbt semantic measure without treating arbitrary expressions as columns."""

    name: str
    agg: str
    expr: str | int | float | None = None
    agg_params: JsonDocument | None = None
    non_additive_dimension: JsonDocument | None = None
    agg_time_dimension: str | None = None


class DbtDefaults(ArtifactModel):
    """Read a semantic model's declared aggregation time dimension."""

    agg_time_dimension: str | None = None


class DbtSemanticModel(DbtNode):
    """Read the narrow semantic fields required for safe simple metric conversion."""

    measures: tuple[DbtMeasure, ...] = ()
    defaults: DbtDefaults = Field(default_factory=DbtDefaults)
    dimensions: tuple[JsonDocument, ...] = ()


class DbtDraftBatch(BoundaryModel):
    """Keep report notes separate from the immutable semantic snapshot."""

    objects: tuple[CatalogObject, ...]
    notes: tuple[str, ...]


def _resources(request: DbtImportRequest, key: str) -> tuple[JsonDocument, ...]:
    resources = request.manifest.root.get(key, {})
    if not isinstance(resources, dict):
        msg = f"dbt manifest {key} must be an object"
        raise ValidationError(msg)
    return tuple(stable_resource(JsonDocument.model_validate(raw)) for raw in resources.values())


def _simple_measure(raw: JsonDocument) -> str | MetricIssue:
    if raw.root.get("type") != "simple":
        return MetricIssue.UNSUPPORTED_METRIC_TYPE
    if raw.root.get("filter"):
        return MetricIssue.UNSUPPORTED_FILTER
    params = raw.root.get("type_params")
    measure = params.get("measure") if isinstance(params, dict) else None
    if isinstance(measure, dict):
        if measure.get("filter"):
            return MetricIssue.UNSUPPORTED_FILTER
        if measure.get("join_to_timespine"):
            return MetricIssue.TIME_SPINE
        if measure.get("fill_nulls_with") is not None:
            return MetricIssue.UNSUPPORTED_NULL_FILL
        measure = measure.get("name")
    return measure if isinstance(measure, str) else MetricIssue.UNRESOLVED_MEASURE


def _missing_column(expression: JsonValue) -> MetricIssue:
    # An implicit field name cannot be an expression. Check exact physical names before
    # classifying an explicit expr, since a registered field can contain SQL punctuation.
    if expression is None or (
        isinstance(expression, str)
        and expression.replace("$", "_").isidentifier()
        and expression.casefold() not in _SQL_VALUES
    ):
        return MetricIssue.MISSING_PHYSICAL_COLUMN
    return MetricIssue.NON_COLUMN_EXPRESSION


def _metric_time(
    semantic: DbtSemanticModel, name: str, columns: dict[str, JsonValue]
) -> MetricTime | MetricIssue:
    dimensions = [
        dimension for dimension in semantic.dimensions if dimension.root.get("name") == name
    ]
    if not dimensions:
        return MetricIssue.MISSING_TIME_FIELD
    if len(dimensions) != 1 or dimensions[0].root.get("type") != "time":
        return MetricIssue.UNSUPPORTED_TIME_FIELD
    dimension = dimensions[0].root
    params = dimension.get("type_params")
    granularity = params.get("time_granularity") if isinstance(params, dict) else None
    expression = dimension.get("expr") or None
    column = expression or name
    if not isinstance(column, str):
        return MetricIssue.NON_COLUMN_EXPRESSION
    if granularity not in ("day", "month", "quarter", "year"):
        return MetricIssue.UNSUPPORTED_TIME_FIELD
    if column not in columns:
        return _missing_column(expression)
    return MetricTime.model_validate({"column": column, "granularity": granularity})


def _metric_measure(
    measure: DbtMeasure, table_id: str, columns: dict[str, JsonValue]
) -> Measure | MetricIssue:
    column = str(measure.expr) if measure.expr is not None else measure.name
    if column not in columns:
        return _missing_column(measure.expr)
    if measure.non_additive_dimension is not None:
        return MetricIssue.NON_ADDITIVE
    if measure.agg not in _AGGREGATIONS or measure.agg_params is not None:
        return MetricIssue.UNSUPPORTED_AGGREGATION
    return Measure.model_validate(
        {
            "table": table_id,
            "column": catalog_id(*catalog_segments(table_id), column),
            "aggregation": measure.agg,
        }
    )


def _definition(
    metric: DbtNode, semantic: DbtSemanticModel, measure: DbtMeasure, table: CatalogObject
) -> MetricDefinition | MetricIssue:
    owner = resource_owner(metric) or resource_owner(semantic)
    if not owner:
        return MetricIssue.MISSING_OWNER
    time = measure.agg_time_dimension or semantic.defaults.agg_time_dimension
    if not time:
        return MetricIssue.MISSING_TIME_FIELD
    columns = table.properties.root.get("columns")
    if not isinstance(columns, dict):
        return MetricIssue.UNRESOLVED_TABLE
    metric_time = _metric_time(semantic, time, columns)
    if isinstance(metric_time, MetricIssue):
        return metric_time
    aggregation = _metric_measure(measure, table.asset_ref.asset_id, columns)
    if isinstance(aggregation, MetricIssue):
        return aggregation
    return MetricDefinition(
        id=metric.unique_id,
        name=metric.name,
        description=metric.description,
        owner=owner,
        measure=aggregation,
        time=metric_time.model_copy(
            update={
                "column": catalog_id(
                    *catalog_segments(table.asset_ref.asset_id), metric_time.column
                )
            }
        ),
    )


def _metric_definition(
    metric: DbtNode,
    raw: JsonDocument,
    semantics: tuple[DbtSemanticModel, ...],
    tables: dict[str, CatalogObject],
) -> MetricDefinition | MetricIssue:
    name = _simple_measure(raw)
    if isinstance(name, MetricIssue):
        return name
    matches = [
        (semantic, measure)
        for semantic in semantics
        for measure in semantic.measures
        if measure.name == name
    ]
    if not matches:
        return MetricIssue.UNRESOLVED_MEASURE
    if len(matches) > 1:
        return MetricIssue.AMBIGUOUS_MEASURE
    semantic, measure = matches[0]
    model_tables = [tables[parent] for parent in semantic.depends_on.nodes if parent in tables]
    if not model_tables:
        return MetricIssue.UNRESOLVED_TABLE
    if len(model_tables) > 1:
        return MetricIssue.AMBIGUOUS_TABLE
    return _definition(metric, semantic, measure, model_tables[0])


def _source_fingerprint(
    raw: JsonDocument,
    semantics: tuple[JsonDocument, ...],
    definition: MetricDefinition | None,
) -> str:
    document = JsonDocument.model_validate(
        {
            "resource": raw.root,
            "semantic_models": [item.root for item in sorted(semantics, key=document_hash)],
            "definition": definition.model_dump(mode="json") if definition else None,
        }
    )
    return document_hash(document)


def _draft(
    source_id: str,
    node: DbtNode,
    raw: JsonDocument,
    raw_semantics: tuple[JsonDocument, ...],
    conversion: MetricDefinition | MetricIssue,
) -> CatalogObject:
    definition = conversion if isinstance(conversion, MetricDefinition) else None
    draft = MetricDraft(
        unique_id=node.unique_id,
        description=node.description,
        definition=definition,
        raw=raw,
        source_fingerprint=_source_fingerprint(raw, raw_semantics, definition),
    )
    return CatalogObject(
        asset_ref=AssetRef(
            asset_type="metric_draft",
            asset_id=catalog_id(source_id, "dbt-draft", node.unique_id),
            display_name=node.name,
        ),
        name=node.name,
        source_id=source_id,
        properties=JsonDocument.model_validate(draft.model_dump(mode="json")),
    )


def metric_drafts(request: DbtImportRequest, tables: dict[str, CatalogObject]) -> DbtDraftBatch:
    """Retain the semantic declarations and explain metrics needing a human definition."""
    raw_semantics = _resources(request, "semantic_models")
    semantics = tuple(DbtSemanticModel.model_validate(raw.root) for raw in raw_semantics)
    # Keep the historical conversion/fingerprint path for all source declarations.
    # Only entries from the metrics collection contribute diagnostics.
    objects = [
        _draft(
            request.source_id,
            model,
            raw,
            raw_semantics,
            _metric_definition(model, raw, semantics, tables),
        )
        for model, raw in zip(semantics, raw_semantics, strict=True)
    ]
    notes: list[str] = []
    omitted = 0
    metrics = ((DbtNode.model_validate(raw.root), raw) for raw in _resources(request, "metrics"))
    for node, raw in sorted(metrics, key=lambda pair: pair[0].unique_id):
        conversion = _metric_definition(node, raw, semantics, tables)
        if isinstance(conversion, MetricIssue):
            if len(notes) < MAX_METRIC_NOTES:
                notes.append(conversion.note(node.unique_id))
            else:
                omitted += 1
        objects.append(_draft(request.source_id, node, raw, raw_semantics, conversion))
    if omitted:
        notes.append(f"Omitted {omitted} additional dbt metric diagnostics.")
    return DbtDraftBatch(objects=tuple(objects), notes=tuple(notes))
