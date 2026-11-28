# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Run bounded, request-local audits over supplied evidence and generated SQLite fixtures."""

from __future__ import annotations

from itertools import chain
from typing import TYPE_CHECKING, Annotated, Literal, Self, cast

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BeforeValidator, Field, computed_field, model_validator

from datakeel.annotation_qa.prediction import rank_predictions
from datakeel.api.errors import register_errors
from datakeel.core.annotation_prediction_models import (
    ClassOrder,
    PredictionArtifact,
    PredictionRankingReport,
    PredictionRow,
    PredictionSnapshot,
    PredictionTarget,
    RankingPolicy,
)
from datakeel.core.metric_models import CompileRequest, DimensionDefinition, MetricCard, QueryLimits
from datakeel.core.metric_verify_models import (
    FixtureColumn,
    FixtureProfile,
    MetricVerificationRequest,
    MetricVerificationResult,
)
from datakeel.core.models import BoundaryModel
from datakeel.core.review_batch_models import (
    AssetId,
    CaptionRecord,
    CaptionVerdict,
    RetainedCaptionReport,
    RetainedCaptionRequest,
    ReviewBatchComparison,
    SimilarityEdge,
)
from datakeel.harness.metric_verify import verify_metric
from datakeel.training.review_batches import compare_review_batches, evaluate_retained_captions

if TYPE_CHECKING:
    from fastapi import Request
    from starlette.types import Message, Receive, Scope, Send

_MAX_RECORDS = 2_000
_MAX_ID_LENGTH = 256
_PreviewAssetId = Annotated[AssetId, Field(max_length=_MAX_ID_LENGTH)]
_MAX_CLASSES = 64
_MAX_INSTANCES = 32
_MAX_FIXTURE_COLUMNS = 16
_MAX_PREDICATES = 16
_MAX_LITERALS = 64


def _limit_array(value: object, maximum: int) -> object:
    if isinstance(value, (list, tuple)):
        items = cast("list[object] | tuple[object, ...]", value)
        if len(items) > maximum:
            msg = f"Audit collection may contain at most {maximum} items"
            raise ValueError(msg)
        return items
    return value


def _check_prediction_width(value: object) -> object:
    if isinstance(value, dict):
        row = cast("dict[str, object]", value)
        _limit_array(row.get("probabilities"), _MAX_CLASSES)
        return row
    return value


def _check_record_count(value: object) -> object:
    return _limit_array(value, _MAX_RECORDS)


type _Records[T] = Annotated[
    tuple[T, ...], Field(max_length=_MAX_RECORDS), BeforeValidator(_check_record_count)
]


class _BoundedAuditRoute(APIRoute):
    async def handle(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Cap actual streamed bytes before JSON decoding, including chunked requests."""
        limit = 32 * 1024 if self.path.endswith("/metric-verify/preview") else 4 * 1024 * 1024
        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise HTTPException(status_code=422, detail="Audit request exceeds the byte limit")
            return message

        await super().handle(scope, limited_receive, send)


router = APIRouter(tags=["research-audits"], route_class=_BoundedAuditRoute)


class PreviewArtifact(PredictionArtifact):
    """Limit the number of predictions and per-row class scores."""

    class_order: ClassOrder = Field(max_length=_MAX_CLASSES)
    rows: _Records[Annotated[PredictionRow, BeforeValidator(_check_prediction_width)]]


class PreviewSnapshot(PredictionSnapshot):
    """Limit the independent collection of current annotation targets."""

    samples: _Records[PredictionTarget]


class LabelRankingPreview(BoundaryModel):
    """Score a versioned artifact against independently supplied current labels."""

    artifact: PreviewArtifact
    snapshot: PreviewSnapshot
    policy: RankingPolicy = Field(default_factory=RankingPolicy)


class PreviewCaptions(RetainedCaptionRequest):
    """Bound both sides of the proposed removal and its directional verdicts."""

    removed: _Records[CaptionRecord]
    retained: _Records[CaptionRecord]
    verdicts: _Records[CaptionVerdict] = ()

    @model_validator(mode="after")
    def bound_identifiers(self) -> Self:
        """Limit IDs that can be repeated as witnesses for many proposed removals."""
        if any(len(r.asset_id) > _MAX_ID_LENGTH for r in chain(self.removed, self.retained)):
            msg = "Caption asset IDs may contain at most 256 characters"
            raise ValueError(msg)
        return self


class PreviewEdge(SimilarityEdge):
    """Limit endpoint IDs repeated in the review and exclusion projections."""

    source_id: _PreviewAssetId
    target_id: _PreviewAssetId


class ReviewBatchesPreview(BoundaryModel):
    """Describe direct similarity observations and an optional caption retention proposal."""

    edges: _Records[PreviewEdge]
    max_cluster_size: int = Field(default=8, ge=1, le=_MAX_RECORDS, strict=True)
    asset_ids: _Records[_PreviewAssetId] = ()
    captions: PreviewCaptions | None = None


class ReviewBatchesResult(ReviewBatchComparison):
    """Keep the full graph comparison and the independent caption evidence together."""

    caption_report: RetainedCaptionReport | None


class PreviewCompileRequest(CompileRequest):
    """Accept only queries for the generated SQLite fixture."""

    dialect: Literal["sqlite", "postgres"] = Field(
        default="sqlite", pattern="^sqlite$", json_schema_extra={"enum": ["sqlite"]}
    )


class PreviewFixture(FixtureProfile):
    """Bound the physical schema and the constraint checks per generated instance."""

    columns: tuple[FixtureColumn, ...] = Field(min_length=1, max_length=_MAX_FIXTURE_COLUMNS)
    unique_keys: tuple[tuple[str, ...], ...] = Field(default=(), max_length=_MAX_FIXTURE_COLUMNS)


class MetricVerifyPreview(BoundaryModel):
    """Bind the query, physical shape and optional revision comparison to a small search."""

    metric: MetricCard
    query: PreviewCompileRequest
    profile: PreviewFixture
    dimensions: tuple[DimensionDefinition, ...] = Field(default=(), max_length=_MAX_FIXTURE_COLUMNS)
    reference_metric: MetricCard | None = None
    max_instances: int = Field(default=_MAX_INSTANCES, strict=True, ge=1, le=_MAX_INSTANCES)
    seed: int = Field(default=0, strict=True, ge=-(2**31), lt=2**31)
    ordered: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def bound_search_inputs(self) -> Self:
        """Bound SQL expression depth and candidate generation before invoking the verifier."""
        filters = [*self.query.filters, *self.metric.definition.filters]
        if self.reference_metric:
            filters.extend(self.reference_metric.definition.filters)
        if (
            len(filters) + len(self.query.slices) > _MAX_PREDICATES
            or len(self.query.group_by) > _MAX_FIXTURE_COLUMNS
        ):
            msg = "Too many fixture predicates or grouping fields"
            raise ValueError(msg)
        literals = sum(len(f.value) if isinstance(f.value, list) else 1 for f in filters)
        if literals + sum(len(d.values) for d in self.dimensions) > _MAX_LITERALS:
            msg = "Too many candidate literals for the generated fixture"
            raise ValueError(msg)
        return self


class MetricVerifyResult(MetricVerificationResult):
    """Preserve the exact witness encoding for replay by clients with one JSON number type."""

    @computed_field
    @property
    def witness_json(self) -> str | None:
        """Retain integral-valued floats and other scalar types in the digested fixture."""
        return self.witness.model_dump_json() if self.witness is not None else None


@router.post("/label-ranking/preview")
def label_ranking(body: LabelRankingPreview) -> PredictionRankingReport:
    """Rank supplied predictions and return the underlying per-group threshold diagnostics."""
    return rank_predictions(body.artifact, body.snapshot, body.policy)


@router.post("/review-batches/preview")
def review_batches(body: ReviewBatchesPreview) -> ReviewBatchesResult:
    """Compare capped review batches with complete connectivity and evaluate caption loss."""
    captions = body.captions
    records = chain(captions.removed, captions.retained) if captions else ()
    comparison = compare_review_batches(
        body.edges,
        body.max_cluster_size,
        asset_ids=chain(body.asset_ids, (record.asset_id for record in records)),
    )
    return ReviewBatchesResult(
        projection=comparison.projection,
        complete_exclusion_components=comparison.complete_exclusion_components,
        caption_report=evaluate_retained_captions(captions) if captions else None,
    )


@router.post("/metric-verify/preview")
def metric_verify(body: MetricVerifyPreview) -> MetricVerifyResult:
    """Compare compiler output with the reference evaluator on private two-row fixtures."""
    result = verify_metric(
        MetricVerificationRequest(
            metric=body.metric,
            query=body.query,
            reference_metric=body.reference_metric,
            dimensions=body.dimensions,
            profile=body.profile,
            max_instances=body.max_instances,
            max_rows=2,
            limits=QueryLimits(timeout_ms=250, max_rows=2),
            seed=body.seed,
            ordered=body.ordered,
        )
    )
    return MetricVerifyResult.model_validate(result, from_attributes=True)


async def _validation_error(_request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):
        raise exc
    # Pydantic may attach the whole input to each failure; keep only the field diagnostics.
    detail = [{k: e[k] for k in ("loc", "msg", "type")} for e in exc.errors()[:8]]
    return JSONResponse(status_code=422, content={"detail": detail})


def create_audit_app() -> FastAPI:
    """Expose the lab schema independently of the application's database-backed write surface."""
    app = FastAPI(title="Datakeel research audits")
    register_errors(app)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.include_router(router)
    return app
