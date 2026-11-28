# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Frozen contracts for source-selected quotations and ranked KG evidence."""

from typing import Literal, Self

from pydantic import Field, model_validator

from datakeel.core.evidence_models import AssertionStatus, ContentRevision, TextSpan
from datakeel.core.kg_product import KGEntity
from datakeel.core.models import AssetRef, BoundaryModel

SpanSupport = Literal["verbatim", "normalized", "candidate_only"]
SpanReviewHint = Literal["head_missing", "tail_missing", "local_negation", "roles_reversed"]


class SourceSpanSelector(BoundaryModel):
    """Select half-open NFC code-point coordinates in one exact UTF-8 source."""

    source_id: str = Field(min_length=1, pattern=r"\S", strict=True)
    raw_bytes_sha256: ContentRevision
    nfc_text_sha256: ContentRevision
    start: int = Field(ge=0, strict=True)
    end: int = Field(gt=0, strict=True)

    @model_validator(mode="after")
    def validate_interval(self) -> Self:
        """Require a nonempty interval before consulting the source."""
        if self.end <= self.start:
            msg = "Source span end must exceed start"
            raise ValueError(msg)
        return self


class RenderedSpan(BoundaryModel):
    """Return source characters with independent match strength and review hints."""

    selector: SourceSpanSelector
    quote: str = Field(min_length=1)
    support: SpanSupport
    review_hints: tuple[SpanReviewHint, ...] = ()


class ReplayQuoteMatch(BoundaryModel):
    """Locate an old text-only quotation inside its originating extraction block."""

    span: TextSpan | None = None
    support: SpanSupport = "candidate_only"


class HybridSearchQuery(BoundaryModel):
    """Filter and bound lexical seeds, one-hop neighbors and final results."""

    text: str = Field(min_length=1, max_length=512, pattern=r"\S")
    source_id: str | None = Field(default=None, min_length=1, pattern=r"\S")
    status: AssertionStatus | None = None
    max_candidates: int = Field(default=50, ge=1, le=500, strict=True)
    max_neighbors: int = Field(default=20, ge=0, le=500, strict=True)


class _AssertionSource(BoundaryModel):
    assertion_id: str
    source: AssetRef


class SearchWitness(_AssertionSource):
    """Identify the mention and its human-review state for a lexical hit."""

    status: AssertionStatus


class NeighborWitness(_AssertionSource):
    """Trace a neighbor contribution to its accepted edge and lexical seed."""

    status: Literal["accepted"] = "accepted"
    seed_id: str
    predicate: str


class HybridSearchHit(BoundaryModel):
    """Explain a single entity's reciprocal rank fusion score."""

    entity: KGEntity
    lexical_rank: int | None = Field(default=None, ge=1)
    neighbor_rank: int | None = Field(default=None, ge=1)
    lexical_witness: SearchWitness | None = None
    neighbor_witness: NeighborWitness | None = None
    score: float = Field(gt=0)
