# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Frozen contracts for native-resolution side-by-side crop review sheets and point checks."""

import math
from typing import Literal, Self

from pydantic import ConfigDict, Field, field_validator, model_validator

from datakeel.core.models import AssetRef, BoundaryModel
from datakeel.core.vision_models import MAX_IMAGE_EDGE, MAX_IMAGES, AssetId, ThumbnailMetadata

MAX_OVERLAY_ITEMS = 64
MAX_POLYGON_POINTS = 256
MAX_REVIEW_OBSERVATIONS = 32
MAX_POINTS_PER_OBSERVATION = 16
ReviewSheetMode = Literal["side_by_side", "blind_source"]
ReviewObservationKind = Literal["missing", "merged", "fragmented", "leakage", "uncertain"]
ReviewUncertainty = Literal["low", "medium", "high"]
CropReviewError = Literal[
    "image_unavailable",
    "image_decode_error",
    "image_limit_exceeded",
    "crop_out_of_bounds",
]


class CropRegion(BoundaryModel):
    """Native EXIF-upright pixel crop rectangle ``[x, y, width, height]``."""

    x: int = Field(ge=0)
    y: int = Field(ge=0)
    width: int = Field(ge=1)
    height: int = Field(ge=1)


class OverlayBox(BoundaryModel):
    """One 2D box in native EXIF-upright pixels to project onto the overlay half."""

    category: str = Field(min_length=1, max_length=128)
    x1: float = Field(allow_inf_nan=False)
    y1: float = Field(allow_inf_nan=False)
    x2: float = Field(allow_inf_nan=False)
    y2: float = Field(allow_inf_nan=False)
    label: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def positive_extent(self) -> Self:
        """Require non-degenerate xyxy bounds."""
        if self.x2 <= self.x1 or self.y2 <= self.y1:
            msg = "Overlay box requires x2 > x1 and y2 > y1"
            raise ValueError(msg)
        return self


class OverlayPolygon(BoundaryModel):
    """One closed polygon in native EXIF-upright pixels to project onto the overlay half."""

    category: str = Field(min_length=1, max_length=128)
    points: tuple[tuple[float, float], ...] = Field(min_length=3, max_length=MAX_POLYGON_POINTS)
    label: str | None = Field(default=None, max_length=64)

    @field_validator("points")
    @classmethod
    def finite_vertices(
        cls, value: tuple[tuple[float, float], ...]
    ) -> tuple[tuple[float, float], ...]:
        """Reject NaN or infinite polygon vertices."""
        for x, y in value:
            if not (math.isfinite(x) and math.isfinite(y)):
                msg = "Overlay polygon vertices must be finite numbers"
                raise ValueError(msg)
        return value


class InspectImageCropsParams(BoundaryModel):
    """Inspect up to four native-resolution crops of one authorized image."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    dataset_id: AssetId
    file_id: AssetId
    crops: tuple[CropRegion, ...] = Field(min_length=1, max_length=MAX_IMAGES)
    mode: ReviewSheetMode = "side_by_side"
    boxes: tuple[OverlayBox, ...] = Field(default=(), max_length=MAX_OVERLAY_ITEMS)
    polygons: tuple[OverlayPolygon, ...] = Field(default=(), max_length=MAX_OVERLAY_ITEMS)

    @field_validator("crops")
    @classmethod
    def unique_crops(cls, value: tuple[CropRegion, ...]) -> tuple[CropRegion, ...]:
        """Reject identical crops in one call so visual budget is never spent twice."""
        keys = [(c.x, c.y, c.width, c.height) for c in value]
        if len(set(keys)) != len(keys):
            msg = "Crop regions must be unique"
            raise ValueError(msg)
        return value


class ReviewSheetGeometry(BoundaryModel):
    """Invertible pixel layout connecting rendered sheet coordinates back to native pixels."""

    mode: ReviewSheetMode
    header_height: int = Field(ge=0, le=64)
    half_width: int = Field(ge=1, le=MAX_IMAGE_EDGE)
    half_height: int = Field(ge=1, le=MAX_IMAGE_EDGE)
    zoom: float = Field(gt=0, allow_inf_nan=False)
    left_origin_x: int = Field(default=0, ge=0)
    right_origin_x: int | None = Field(default=None, ge=1)
    content_origin_y: int = Field(ge=0, le=64)
    overlay_boxes_drawn: int = Field(default=0, ge=0)
    overlay_polygons_drawn: int = Field(default=0, ge=0)


class CropReviewEvidence(BoundaryModel):
    """Audit record for one rendered review sheet without raw image bytes."""

    asset_ref: AssetRef
    crop: CropRegion
    source_sha256: str | None = None
    image_width: int | None = Field(default=None, ge=1)
    image_height: int | None = Field(default=None, ge=1)
    sheet: ReviewSheetGeometry | None = None
    thumbnail: ThumbnailMetadata | None = None
    error: CropReviewError | None = None


class CropReviewInspection(BoundaryModel):
    """Durable inspection summary rehydrated across model turns via exact fingerprint checks."""

    dataset_id: AssetId
    file_id: AssetId
    mode: ReviewSheetMode
    boxes: tuple[OverlayBox, ...] = ()
    polygons: tuple[OverlayPolygon, ...] = ()
    crops: tuple[CropReviewEvidence, ...] = Field(min_length=1, max_length=MAX_IMAGES)


class CropReviewInspectionResult(BoundaryModel):
    """Publish the crop review sheet output schema in the ontology registry."""

    function: Literal["inspect_image_crops"] = "inspect_image_crops"
    asset_refs: list[AssetRef]
    data: CropReviewInspection


class ReviewPointObservation(BoundaryModel):
    """One structured reviewer observation anchored to native image coordinates."""

    kind: ReviewObservationKind
    points: tuple[tuple[float, float], ...] = Field(
        min_length=1, max_length=MAX_POINTS_PER_OBSERVATION
    )
    negative_points: tuple[tuple[float, float], ...] = Field(
        default=(), max_length=MAX_POINTS_PER_OBSERVATION
    )
    reason: str = Field(min_length=1, max_length=500)
    uncertainty: ReviewUncertainty = "medium"


class ReviewPointReport(BoundaryModel):
    """Untrusted reviewer JSON checked strictly against image checksum and bounds."""

    schema_version: Literal["review-points/1"] = "review-points/1"
    image_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    coordinate_space: Literal["native"] = "native"
    reviewer: str = Field(min_length=1, max_length=128)
    observations: tuple[ReviewPointObservation, ...] = Field(
        default=(), max_length=MAX_REVIEW_OBSERVATIONS
    )


class ReviewPointValidationResult(BoundaryModel):
    """Report exact coordinate errors without silently clipping invalid points."""

    valid: bool
    verified_observations: int = Field(ge=0)
    errors: tuple[str, ...] = ()
