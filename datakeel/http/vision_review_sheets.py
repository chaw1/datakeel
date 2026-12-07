# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Render bounded native-resolution side-by-side crop review sheets and validate review points."""

import base64
import hashlib
import math
import warnings
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw
from pydantic import SecretStr

from datakeel.core.models import AssetRef
from datakeel.core.transcription_errors import TranscriptionUnavailableError
from datakeel.core.transcription_models import ImageInput
from datakeel.core.vision_crop_models import (
    CropRegion,
    CropReviewEvidence,
    OverlayBox,
    OverlayPolygon,
    ReviewPointReport,
    ReviewPointValidationResult,
    ReviewSheetGeometry,
    ReviewSheetMode,
)
from datakeel.core.vision_models import (
    MAX_IMAGE_EDGE,
    MAX_SOURCE_BYTES,
    MAX_SOURCE_PIXELS,
    MAX_THUMBNAIL_BYTES,
    ImageBlock,
    ThumbnailMetadata,
)
from datakeel.transcription.images import normalize_image

SHEET_HEADER_HEIGHT = 24
_MAX_ZOOM_IN = 4.0
_MIN_HALF_WIDTH = 32
_HEADER_BG = (24, 28, 36)
_HEADER_FG = (236, 240, 248)
_DIVIDER_COLOR = (255, 210, 64)
_PALETTE: tuple[tuple[int, int, int], ...] = (
    (255, 92, 51),
    (46, 204, 113),
    (56, 182, 255),
    (255, 204, 0),
    (232, 92, 255),
    (0, 224, 198),
)


def decode_authorized_image(path: Path) -> tuple[ImageInput | None, str | None]:
    """Decode and EXIF-orient an authorized image with hard byte, pixel and frame caps."""
    try:
        with path.open("rb") as source:
            content = source.read(MAX_SOURCE_BYTES + 1)
        if len(content) > MAX_SOURCE_BYTES:
            return None, "image_limit_exceeded"
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(content)) as header:
                if (
                    header.width * header.height > MAX_SOURCE_PIXELS
                    or getattr(header, "n_frames", 1) != 1
                ):
                    return None, "image_limit_exceeded"
            return normalize_image(content), None
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        return None, "image_limit_exceeded"
    except (OSError, ValueError, TranscriptionUnavailableError):
        return None, "image_decode_error"


def _initial_zoom(crop: CropRegion, mode: ReviewSheetMode) -> float:
    max_half_w = MAX_IMAGE_EDGE // 2 if mode == "side_by_side" else MAX_IMAGE_EDGE
    max_half_h = MAX_IMAGE_EDGE - SHEET_HEADER_HEIGHT
    fit_scale = min(max_half_w / crop.width, max_half_h / crop.height)
    if fit_scale >= 1.0:
        # Use integer nearest-neighbor magnification when enlarging tiny crops so pixel edges stay
        # sharp and no synthetic detail is invented.
        return float(max(1, min(int(fit_scale), int(_MAX_ZOOM_IN))))
    return fit_scale


def _resize_crop(region: Image.Image, target_w: int, target_h: int, zoom: float) -> Image.Image:
    if (target_w, target_h) == region.size:
        return region.copy()
    method = Image.Resampling.NEAREST if zoom >= 1.0 else Image.Resampling.LANCZOS
    return region.resize((target_w, target_h), method)


def _intersects_box(crop: CropRegion, box: OverlayBox) -> bool:
    return (
        box.x2 > crop.x
        and box.x1 < crop.x + crop.width
        and box.y2 > crop.y
        and box.y1 < crop.y + crop.height
    )


def _intersects_polygon(crop: CropRegion, polygon: OverlayPolygon) -> bool:
    xs = [pt[0] for pt in polygon.points]
    ys = [pt[1] for pt in polygon.points]
    return (
        max(xs) > crop.x
        and min(xs) < crop.x + crop.width
        and max(ys) > crop.y
        and min(ys) < crop.y + crop.height
    )


def _draw_overlays(
    draw: ImageDraw.ImageDraw,
    crop: CropRegion,
    zoom: float,
    origin: tuple[int, int],
    boxes: tuple[OverlayBox, ...],
    polygons: tuple[OverlayPolygon, ...],
) -> tuple[int, int]:
    origin_x, origin_y = origin
    boxes_drawn = 0
    for index, box in enumerate(boxes):
        if not _intersects_box(crop, box):
            continue
        color = _PALETTE[index % len(_PALETTE)]
        x1 = origin_x + (box.x1 - crop.x) * zoom
        y1 = origin_y + (box.y1 - crop.y) * zoom
        x2 = origin_x + (box.x2 - crop.x) * zoom
        y2 = origin_y + (box.y2 - crop.y) * zoom
        draw.rectangle([x1, y1, x2, y2], outline=color, width=2)
        tag = box.label or f"B{index}"
        draw.text((max(origin_x, x1 + 2), max(origin_y, y1 + 2)), tag, fill=color)
        boxes_drawn += 1

    polygons_drawn = 0
    for index, polygon in enumerate(polygons):
        if not _intersects_polygon(crop, polygon):
            continue
        color = _PALETTE[(boxes_drawn + index) % len(_PALETTE)]
        pts = [
            (origin_x + (px - crop.x) * zoom, origin_y + (py - crop.y) * zoom)
            for px, py in polygon.points
        ]
        draw.polygon(pts, outline=color, width=2)
        tag = polygon.label or f"P{index}"
        draw.text((max(origin_x, pts[0][0] + 2), max(origin_y, pts[0][1] + 2)), tag, fill=color)
        polygons_drawn += 1
    return boxes_drawn, polygons_drawn


def _compose_sheet(
    cropped: Image.Image,
    crop: CropRegion,
    mode: ReviewSheetMode,
    zoom: float,
    boxes: tuple[OverlayBox, ...],
    polygons: tuple[OverlayPolygon, ...],
) -> tuple[Image.Image, ReviewSheetGeometry]:
    half_w = max(
        1,
        min(
            MAX_IMAGE_EDGE // 2 if mode == "side_by_side" else MAX_IMAGE_EDGE,
            round(crop.width * zoom),
        ),
    )
    half_h = max(1, min(MAX_IMAGE_EDGE - SHEET_HEADER_HEIGHT, round(crop.height * zoom)))
    effective_zoom = half_w / crop.width
    panel = _resize_crop(cropped, half_w, half_h, effective_zoom)
    total_w = half_w * 2 if mode == "side_by_side" else half_w
    total_h = SHEET_HEADER_HEIGHT + half_h
    canvas = Image.new("RGB", (total_w, total_h), _HEADER_BG)
    canvas.paste(panel, (0, SHEET_HEADER_HEIGHT))
    draw = ImageDraw.Draw(canvas)
    boxes_drawn = 0
    polygons_drawn = 0
    right_origin: int | None = None
    if mode == "side_by_side":
        right_origin = half_w
        canvas.paste(panel, (right_origin, SHEET_HEADER_HEIGHT))
        boxes_drawn, polygons_drawn = _draw_overlays(
            draw, crop, effective_zoom, (right_origin, SHEET_HEADER_HEIGHT), boxes, polygons
        )
        draw.line(
            [(right_origin, SHEET_HEADER_HEIGHT), (right_origin, total_h)], fill=_DIVIDER_COLOR
        )
        banner = (
            f"RAW | OVERLAY ({crop.x},{crop.y},{crop.width}x{crop.height}) z={effective_zoom:.2f}"
        )
    else:
        banner = (
            f"BLIND SOURCE ({crop.x},{crop.y},{crop.width}x{crop.height}) z={effective_zoom:.2f}"
        )
    draw.text((4, 6), banner, fill=_HEADER_FG)
    geometry = ReviewSheetGeometry(
        mode=mode,
        header_height=SHEET_HEADER_HEIGHT,
        half_width=half_w,
        half_height=half_h,
        zoom=effective_zoom,
        left_origin_x=0,
        right_origin_x=right_origin,
        content_origin_y=SHEET_HEADER_HEIGHT,
        overlay_boxes_drawn=boxes_drawn,
        overlay_polygons_drawn=polygons_drawn,
    )
    return canvas, geometry


def render_crop_sheet(
    normalized: ImageInput,
    ref: AssetRef,
    crop: CropRegion,
    mode: ReviewSheetMode,
    boxes: tuple[OverlayBox, ...] = (),
    polygons: tuple[OverlayPolygon, ...] = (),
) -> tuple[CropReviewEvidence, ImageBlock | None]:
    """Render one bounded review sheet or report crop_out_of_bounds without clipping."""
    if crop.x + crop.width > normalized.width or crop.y + crop.height > normalized.height:
        return (
            CropReviewEvidence(
                asset_ref=ref,
                crop=crop,
                source_sha256=normalized.image_hash,
                image_width=normalized.width,
                image_height=normalized.height,
                error="crop_out_of_bounds",
            ),
            None,
        )
    with Image.open(BytesIO(normalized.png)) as source:
        cropped = source.crop((crop.x, crop.y, crop.x + crop.width, crop.y + crop.height)).convert(
            "RGB"
        )
    zoom = _initial_zoom(crop, mode)
    while True:
        canvas, geometry = _compose_sheet(cropped, crop, mode, zoom, boxes, polygons)
        output = BytesIO()
        canvas.save(output, format="JPEG", quality=85)
        encoded = output.getvalue()
        if len(encoded) <= MAX_THUMBNAIL_BYTES or geometry.half_width <= _MIN_HALF_WIDTH:
            break
        zoom *= 0.75
    metadata = ThumbnailMetadata(
        width=canvas.width,
        height=canvas.height,
        byte_length=len(encoded),
        sha256=hashlib.sha256(encoded).hexdigest(),
    )
    return (
        CropReviewEvidence(
            asset_ref=ref,
            crop=crop,
            source_sha256=normalized.image_hash,
            image_width=normalized.width,
            image_height=normalized.height,
            sheet=geometry,
            thumbnail=metadata,
        ),
        ImageBlock(
            asset_ref=ref,
            thumbnail=metadata,
            data=SecretStr(base64.b64encode(encoded).decode("ascii")),
        ),
    )


def sheet_to_native(
    crop: CropRegion, sheet: ReviewSheetGeometry, rx: float, ry: float
) -> tuple[float, float] | None:
    """Invert a rendered sheet coordinate (from either left or right half) to native pixels."""
    if not (math.isfinite(rx) and math.isfinite(ry)):
        return None
    if ry < sheet.content_origin_y or ry >= sheet.content_origin_y + sheet.half_height:
        return None
    if rx < 0:
        return None
    if rx < sheet.half_width:
        local_x = rx
    elif sheet.right_origin_x is not None and rx < sheet.right_origin_x + sheet.half_width:
        local_x = rx - sheet.right_origin_x
    else:
        return None
    local_y = ry - sheet.content_origin_y
    return (crop.x + local_x / sheet.zoom, crop.y + local_y / sheet.zoom)


def validate_review_observations(
    report: ReviewPointReport,
    *,
    expected_sha256: str,
    image_width: int,
    image_height: int,
) -> ReviewPointValidationResult:
    """Validate reviewer-supplied native points strictly; never clip out-of-bounds coordinates."""
    errors: list[str] = []
    if report.image_sha256 != expected_sha256:
        errors.append("image_sha256 does not match the inspected canonical image")
    verified = 0
    for idx, obs in enumerate(report.observations):
        obs_ok = True
        for group_name, pts in (("points", obs.points), ("negative_points", obs.negative_points)):
            for p_idx, (px, py) in enumerate(pts):
                if not (math.isfinite(px) and math.isfinite(py)):
                    errors.append(f"observation[{idx}].{group_name}[{p_idx}] is non-finite")
                    obs_ok = False
                elif not (0.0 <= px < image_width and 0.0 <= py < image_height):
                    errors.append(
                        f"observation[{idx}].{group_name}[{p_idx}]=({px},{py}) "
                        f"outside native bounds {image_width}x{image_height}"
                    )
                    obs_ok = False
        if obs_ok:
            verified += 1
    return ReviewPointValidationResult(
        valid=not errors,
        verified_observations=verified if not errors else 0,
        errors=tuple(errors),
    )
