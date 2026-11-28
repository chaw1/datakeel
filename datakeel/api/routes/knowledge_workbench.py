# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Compute bounded knowledge and memory previews exclusively from caller-supplied inputs."""

from __future__ import annotations

import hashlib
from collections import Counter
from datetime import UTC, datetime, timedelta
from functools import cache
from http import HTTPStatus
from typing import TYPE_CHECKING, Annotated, Literal, Self

from fastapi import APIRouter, HTTPException
from fastapi.routing import APIRoute
from pydantic import Field, model_validator

from datakeel.core import document_interchange_models as layout
from datakeel.core.evidence_models import Assertion, AssertionStatus, EvidenceAnchor, ExtractorRef
from datakeel.core.kg_contracts import ExtractedRelation
from datakeel.core.kg_grounding_models import (
    HybridSearchHit,
    HybridSearchQuery,
    RenderedSpan,
    SourceSpanSelector,
)
from datakeel.core.kg_queries import KGEntityView, KGQueryResult, KGRelationView
from datakeel.core.kg_registry import register_kg_schema
from datakeel.core.memory_models import MemoryEntry, MemoryUseScope, MemoryWrite
from datakeel.core.models import AssetRef, BoundaryModel
from datakeel.datasheets.document_chunking import chunk_document
from datakeel.datasheets.document_interchange import locate_span, parse_document_interchange
from datakeel.kg.hybrid_search import hybrid_search
from datakeel.kg.loader import get_schema
from datakeel.kg.span_render import render_span
from datakeel.memory.conflict_veto import conflict_reason
from datakeel.memory.retention import RetentionLevel, RetentionState

if TYPE_CHECKING:
    from starlette.types import Message, Receive, Scope, Send

_MAX_BODY = 256 * 1024
_PREVIEW = "workbench"
_EPOCH = datetime(2000, 1, 1, tzinfo=UTC)
_Name = Annotated[str, Field(max_length=256, pattern=r"\S")]
_Day = Annotated[int, Field(strict=True, ge=0, le=365)]


class _PreviewRoute(APIRoute):
    async def handle(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Count the body before JSON decoding, including requests without a declared length."""
        size = 0

        async def bounded_receive() -> Message:
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > _MAX_BODY:
                raise HTTPException(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Preview exceeds 256 KiB")
            return message

        await super().handle(scope, bounded_receive, send)


router = APIRouter(prefix="/api", tags=["knowledge workbench"], route_class=_PreviewRoute)


class SpanRequest(BoundaryModel):
    """Preserve the original UTF-8 source independently of the frozen selector."""

    source_id: _Name
    source_text: str = Field(min_length=1, max_length=32768)
    selector: SourceSpanSelector
    reported_quote: str | None = Field(default=None, max_length=32768)
    relation: ExtractedRelation | None = None


@router.post("/kg/grounding/verify-span")
def verify_span(request: SpanRequest) -> RenderedSpan:
    """Verify both revisions and render the selected Unicode scalar interval on the server."""
    return render_span(
        request.source_id,
        request.source_text.encode(),
        request.selector,
        reported_quote=request.reported_quote,
        relation=request.relation,
    )


class LexicalCandidate(BoundaryModel):
    """Identify an entity mentioned in this simulated projection."""

    id: _Name
    name: _Name
    type: _Name = "system"
    status: AssertionStatus = "candidate"


class SearchEdge(BoundaryModel):
    """Identify a directed relation and its review status in this projection."""

    id: _Name
    head: _Name
    tail: _Name
    predicate: _Name
    status: AssertionStatus = "accepted"


class SearchRequest(BoundaryModel):
    """Supply all projection rows locally; referenced endpoints must exist."""

    query: HybridSearchQuery
    candidates: tuple[LexicalCandidate, ...] = Field(max_length=500)
    edges: tuple[SearchEdge, ...] = Field(max_length=1000)


class SearchPreview(BoundaryModel):
    """Expose one reciprocal vote per eligible channel and its evidence witness."""

    hits: tuple[HybridSearchHit, ...]


@cache
def _edge_predicates() -> frozenset[str]:
    schema = get_schema()
    register_kg_schema(schema)
    return frozenset(f"kg.{relation.name}" for relation in schema.relations) | {"kg.same_as"}


def _assertion(
    key: str,
    subject: AssetRef,
    predicate: str,
    target: AssetRef,
    status: AssertionStatus,
    anchor: EvidenceAnchor,
) -> Assertion:
    return Assertion(
        id=key,
        subject=subject,
        predicate=predicate,
        object=target,
        status=status,
        anchors=(anchor,),
        extractor=ExtractorRef(id=_PREVIEW, version="1"),
        producer_event_id=_PREVIEW,
        run_id=_PREVIEW,
        created_at=_EPOCH,
    )


def _graph(request: SearchRequest) -> KGQueryResult:
    predicates = _edge_predicates()
    # The witnesses identify only the supplied projection and never claim a stored source.
    digest = hashlib.sha256(request.model_dump_json(exclude={"query"}).encode()).hexdigest()
    anchor = EvidenceAnchor(
        asset_ref=AssetRef(asset_type="file", asset_id=_PREVIEW, version=digest),
        content_revision=digest,
    )
    nodes: dict[str, KGEntityView] = {}
    for item in request.candidates:
        if item.id in nodes:
            msg = "Candidate identities must be unique"
            raise ValueError(msg)
        ref = AssetRef(asset_type="kg_entity", asset_id=item.id, version=digest)
        mention = _assertion(
            "mention:" + item.id,
            ref,
            "kg.mentions",
            anchor.asset_ref,
            item.status,
            anchor,
        )
        nodes[item.id] = KGEntityView(
            asset_ref=ref,
            name=item.name,
            type=item.type,
            mention_count=1,
            mentions=(mention,),
        )
    edge_ids = {edge.id for edge in request.edges}
    if len(edge_ids) != len(request.edges) or any("mention:" + key in edge_ids for key in nodes):
        msg = "Edge identities must be unique and distinct from mention identities"
        raise ValueError(msg)
    relations: list[KGRelationView] = []
    for edge in request.edges:
        if edge.head not in nodes or edge.tail not in nodes or edge.predicate not in predicates:
            msg = "Edge requires two declared entities and a registered graph predicate"
            raise ValueError(msg)
        head, tail = nodes[edge.head], nodes[edge.tail]
        assertion = _assertion(
            edge.id,
            head.asset_ref,
            edge.predicate,
            tail.asset_ref,
            edge.status,
            anchor,
        )
        relations.append(
            KGRelationView(
                assertion=assertion,
                head=head,
                tail=tail,
                extractor=_PREVIEW,
                model=_PREVIEW,
                extraction_id=_PREVIEW,
            )
        )
    return KGQueryResult(
        version_id=digest, entities=tuple(nodes.values()), relations=tuple(relations)
    )


@router.post("/kg/grounding/hybrid-search")
def search_preview(request: SearchRequest) -> SearchPreview:
    """Rank lexical matches and their bounded, accepted one-hop neighbors."""
    return SearchPreview(hits=hybrid_search(_graph(request), request.query))


class ChunkRequest(BoundaryModel):
    """Receive the original layout JSON spelling so its byte hash remains reproducible."""

    document: str = Field(min_length=1, max_length=131072)
    max_chars: int = Field(default=1024, strict=True, ge=1, le=32768)
    max_tokens: int = Field(default=4096, strict=True, ge=1, le=131072)
    span: layout.TextSpan | None = None


class ChunkPreview(BoundaryModel):
    """Bind the chunks and any requested reverse lookup to a single projection."""

    projection: layout.NormalizedDocumentProjection
    chunks: tuple[layout.HybridChunk, ...]
    geometry: tuple[layout.ProjectedBlock, ...]


@router.post("/datasheets/interchange/chunk-preview")
def chunk_preview(request: ChunkRequest) -> ChunkPreview:
    """Parse original layout bytes, locate the requested span and pack heading-aware chunks."""
    projection = parse_document_interchange(request.document.encode())
    span = request.span
    geometry = locate_span(projection, span.start, span.end) if span else ()
    chunks = chunk_document(projection, max_chars=request.max_chars, max_tokens=request.max_tokens)
    return ChunkPreview(projection=projection, chunks=chunks, geometry=geometry)


class InspectRequest(BoundaryModel):
    """Inspect a pair of explicit memories and simulate successful uses on whole days."""

    left: MemoryWrite
    right: MemoryWrite
    initial_level: RetentionLevel = RetentionLevel.STANDARD
    initial_strength: float = Field(default=1.0, strict=True, ge=0.05, le=3)
    days: int = Field(default=60, strict=True, ge=1, le=365)
    use_days: tuple[_Day, ...] = Field(default=(), max_length=64)

    @model_validator(mode="after")
    def validate_schedule(self) -> Self:
        """Keep every requested successful use inside the simulated horizon."""
        if any(day > self.days for day in self.use_days):
            msg = "Use day exceeds the simulation horizon"
            raise ValueError(msg)
        return self


class RetentionPoint(BoundaryModel):
    """Compare uninterrupted decay to strength and level on either side of today's events."""

    day: int
    ephemeral: float
    standard: float
    durable: float
    before_strength: float
    strength: float
    before_level: RetentionLevel
    level: RetentionLevel


class RetentionTransition(BoundaryModel):
    """Record a level change at its actual instant, including several uses on one day."""

    day: int
    from_level: RetentionLevel
    to_level: RetentionLevel
    before_strength: float
    strength: float
    cause: Literal["decay", "use"]


class InspectPreview(BoundaryModel):
    """Return the merge guard's first reason and the simulated retention trajectory."""

    veto: bool
    reason: str | None
    points: tuple[RetentionPoint, ...]
    transitions: tuple[RetentionTransition, ...]


def _memory(candidate: MemoryWrite, key: str, strength: float) -> MemoryEntry:
    return MemoryEntry(
        id=key,
        content=candidate.content,
        dataset_id=candidate.dataset_id,
        created_at=_EPOCH,
        reinforced_at=_EPOCH,
        strength=strength,
    )


def _record_transition(
    events: list[RetentionTransition],
    previous: RetentionState,
    current: RetentionState,
    cause: Literal["decay", "use"],
) -> None:
    if previous.level != current.level:
        events.append(
            RetentionTransition(
                day=(current.anchored_at - _EPOCH).days,
                from_level=previous.level,
                to_level=current.level,
                before_strength=previous.strength_at(current.anchored_at),
                strength=current.strength,
                cause=cause,
            )
        )


def _simulate(
    request: InspectRequest,
    entry: MemoryEntry,
) -> tuple[tuple[RetentionPoint, ...], tuple[RetentionTransition, ...]]:
    fixed = {level: RetentionState.from_entry(entry, level, _EPOCH) for level in RetentionLevel}
    segment = fixed[request.initial_level]
    uses = Counter(request.use_days)
    points: list[RetentionPoint] = []
    events: list[RetentionTransition] = []
    for day in range(request.days + 1):
        now = _EPOCH + timedelta(days=day)
        state = segment.advance(now)
        _record_transition(events, segment, state, "decay")
        before_strength = state.strength
        for _ in range(uses[day]):
            scope = MemoryUseScope(
                root_conversation_id=_PREVIEW,
                user_message_number=len(state.question_uses) + 1,
            )
            reinforced = state.record_use(scope, now, succeeded=True)
            _record_transition(events, state, reinforced, "use")
            state = reinforced
        points.append(
            RetentionPoint(
                day=day,
                ephemeral=fixed[RetentionLevel.EPHEMERAL].strength_at(now),
                standard=fixed[RetentionLevel.STANDARD].strength_at(now),
                durable=fixed[RetentionLevel.DURABLE].strength_at(now),
                before_strength=before_strength,
                strength=state.strength,
                before_level=segment.level,
                level=state.level,
            )
        )
        # Sampling is read-only. A level change or reinforcement starts the next segment.
        if state.level != segment.level or uses[day]:
            segment = state
    return tuple(points), tuple(events)


@router.post("/memory/retention/inspect")
def inspect_retention(request: InspectRequest) -> InspectPreview:
    """Inspect the conflict veto and simulate daily hysteresis without touching stored memory."""
    left = _memory(request.left, "left", request.initial_strength)
    reason = conflict_reason(left, _memory(request.right, "right", request.initial_strength))
    points, transitions = _simulate(request, left)
    return InspectPreview(
        veto=reason is not None, reason=reason, points=points, transitions=transitions
    )
