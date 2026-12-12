# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Frozen contracts for overlapping tiled prelabeling, raw candidate pools and offline sweeps."""

from typing import Literal, Self

from pydantic import Field, model_validator

from datakeel.core.models import BoundaryModel

MAX_CANDIDATE_LABEL_LENGTH = 128
TileScale = Literal["whole", "tile"]
SuppressionReason = Literal[
    "low_confidence",
    "small_area",
    "internal_edge_truncated",
    "nms_duplicate",
    "containment_duplicate",
]


class TilingConfig(BoundaryModel):
    """Configure multi-scale overlapping crops and cross-tile proposal merging."""

    tile_size: int = Field(default=512, ge=64, le=4096)
    overlap: int = Field(default=128, ge=0, le=2048)
    include_full_image: bool = True
    exclude_internal_edge_margin: float = Field(default=2.0, ge=0.0, le=64.0, allow_inf_nan=False)
    nms_iou_threshold: float = Field(default=0.5, gt=0.0, le=1.0, allow_inf_nan=False)
    containment_threshold: float | None = Field(default=0.87, gt=0.0, le=1.0, allow_inf_nan=False)
    containment_max_area_ratio: float = Field(default=2.2, gt=1.0, le=20.0, allow_inf_nan=False)
    min_box_area: float = Field(default=1.0, ge=0.0, allow_inf_nan=False)
    min_confidence: float = Field(default=0.0, ge=0.0, le=1.0, allow_inf_nan=False)
    max_tiles: int = Field(default=36, ge=1, le=256)

    @model_validator(mode="after")
    def overlap_smaller_than_tile(self) -> Self:
        """Require positive stride so tiling terminates deterministically."""
        if self.overlap >= self.tile_size:
            msg = "Tiling overlap must be strictly smaller than tile_size"
            raise ValueError(msg)
        return self


class TileWindow(BoundaryModel):
    """One native-pixel crop window planned over a full source image."""

    tile_id: str = Field(min_length=1, max_length=64)
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    full_width: int = Field(ge=1)
    full_height: int = Field(ge=1)
    scale: TileScale


class RawCandidate(BoundaryModel):
    """One unfiltered detection retained before downstream score, edge or duplicate gates."""

    candidate_id: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=MAX_CANDIDATE_LABEL_LENGTH)
    box: tuple[float, float, float, float]
    confidence: float | None = Field(default=None, ge=0.0, le=1.0, allow_inf_nan=False)
    tile_id: str = Field(min_length=1, max_length=64)
    scale: TileScale = "tile"
    touches_internal_edge: bool = False
    touches_outer_edge: bool = False
    mirrored_iou: float | None = Field(default=None, ge=0.0, le=1.0, allow_inf_nan=False)


class SuppressedCandidate(BoundaryModel):
    """Audit link explaining why a raw candidate was suppressed and what replaced it."""

    candidate_id: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=MAX_CANDIDATE_LABEL_LENGTH)
    reason: SuppressionReason
    retained_id: str | None = None
    detail: str = Field(default="", max_length=200)


class SelectionPolicy(BoundaryModel):
    """Offline re-selection thresholds applied to a saved raw candidate pool without API calls."""

    min_confidence: float = Field(default=0.0, ge=0.0, le=1.0, allow_inf_nan=False)
    min_box_area: float = Field(default=1.0, ge=0.0, allow_inf_nan=False)
    exclude_internal_edge: bool = True
    nms_iou_threshold: float = Field(default=0.5, gt=0.0, le=1.0, allow_inf_nan=False)
    containment_threshold: float | None = Field(default=0.87, gt=0.0, le=1.0, allow_inf_nan=False)
    containment_max_area_ratio: float = Field(default=2.2, gt=1.0, le=20.0, allow_inf_nan=False)

    @classmethod
    def from_tiling(cls, config: TilingConfig) -> "SelectionPolicy":
        """Build the default selection policy bound to one tiling configuration."""
        return cls(
            min_confidence=config.min_confidence,
            min_box_area=config.min_box_area,
            exclude_internal_edge=config.exclude_internal_edge_margin > 0,
            nms_iou_threshold=config.nms_iou_threshold,
            containment_threshold=config.containment_threshold,
            containment_max_area_ratio=config.containment_max_area_ratio,
        )


class SelectionGateCounts(BoundaryModel):
    """Explicit per-gate drop counts so selection sensitivity is fully auditable."""

    raw_total: int = Field(ge=0)
    kept: int = Field(ge=0)
    low_confidence: int = Field(default=0, ge=0)
    small_area: int = Field(default=0, ge=0)
    internal_edge_truncated: int = Field(default=0, ge=0)
    nms_duplicate: int = Field(default=0, ge=0)
    containment_duplicate: int = Field(default=0, ge=0)


class CandidateSelectionResult(BoundaryModel):
    """Retained proposals, suppression provenance, and per-gate counts from one selection pass."""

    kept: tuple[RawCandidate, ...] = ()
    suppressed: tuple[SuppressedCandidate, ...] = ()
    counts: SelectionGateCounts


class ThresholdSweepPoint(BoundaryModel):
    """One offline confidence cutoff evaluated against the same saved raw candidate pool."""

    min_confidence: float = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    kept_count: int = Field(ge=0)
    suppressed_count: int = Field(ge=0)


class CandidatePoolAudit(BoundaryModel):
    """Zero-cost offline diagnostic summary of a saved raw candidate pool."""

    raw_total: int = Field(ge=0)
    tile_count: int = Field(ge=0)
    score_min: float | None = None
    score_median: float | None = None
    score_max: float | None = None
    sweep: tuple[ThresholdSweepPoint, ...] = ()
