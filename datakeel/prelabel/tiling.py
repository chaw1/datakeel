# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Pure-geometry overlapping tiling, internal-edge filtering, containment dedupe and pool audits."""

from statistics import median

from PIL import Image

from datakeel.core.errors import ValidationError
from datakeel.core.prelabel_models import CloudModelConfig
from datakeel.core.prelabel_tiling_models import (
    CandidatePoolAudit,
    CandidateSelectionResult,
    RawCandidate,
    SelectionGateCounts,
    SelectionPolicy,
    SuppressedCandidate,
    ThresholdSweepPoint,
    TileWindow,
    TilingConfig,
)
from datakeel.prelabel.images import SentImage, encode_tile_view, encode_view
from datakeel.prelabel.parse import Box, Detection, ParsedReply

_DEFAULT_SWEEP: tuple[float, ...] = (0.0, 0.25, 0.5, 0.7, 0.85)


def _axis_count(length: int, config: TilingConfig) -> int:
    stride = config.tile_size - config.overlap
    span = max(0, length - config.tile_size)
    return 1 + (span + stride - 1) // stride


def _axis_starts(length: int, tile_size: int, count: int) -> tuple[int, ...]:
    if count == 1:
        return (0,)
    span = length - tile_size
    return tuple(round(index * span / (count - 1)) for index in range(count))


def plan_tiles(width: int, height: int, config: TilingConfig) -> tuple[TileWindow, ...]:
    """Cover an image with overlapping tiles without padding invented pixels; enforce max_tiles."""
    if width < 1 or height < 1:
        msg = "Image dimensions must be positive integers"
        raise ValidationError(msg)
    columns, rows = _axis_count(width, config), _axis_count(height, config)
    count = columns * rows
    if config.include_full_image and count > 1:
        count += 1
    if count > config.max_tiles:
        msg = (
            f"Planned {count} tiles for {width}x{height} image, exceeding "
            f"max_tiles={config.max_tiles}; adjust tile_size, overlap, or max_tiles"
        )
        raise ValidationError(msg)
    windows: list[TileWindow] = []
    if config.include_full_image:
        windows.append(
            TileWindow(
                tile_id="whole",
                x=0,
                y=0,
                width=width,
                height=height,
                full_width=width,
                full_height=height,
                scale="whole",
            )
        )
    if count > len(windows):
        xs = _axis_starts(width, config.tile_size, columns)
        ys = _axis_starts(height, config.tile_size, rows)
        for row, y in enumerate(ys):
            tile_h = min(config.tile_size, height - y)
            for col, x in enumerate(xs):
                tile_w = min(config.tile_size, width - x)
                windows.append(
                    TileWindow(
                        tile_id=f"tile-{row}-{col}",
                        x=x,
                        y=y,
                        width=tile_w,
                        height=tile_h,
                        full_width=width,
                        full_height=height,
                        scale="tile",
                    )
                )
    return tuple(windows)


def touches_internal_edge(box: Box, tile: TileWindow, margin: float) -> bool:
    """Return True when a box touches an interior tile seam rather than a true image border."""
    if tile.scale == "whole" or margin <= 0:
        return False
    x1, y1, x2, y2 = box
    right_tile = tile.x + tile.width
    bottom_tile = tile.y + tile.height
    return (
        (tile.x > 0 and x1 - tile.x <= margin)
        or (tile.y > 0 and y1 - tile.y <= margin)
        or (right_tile < tile.full_width and right_tile - x2 <= margin)
        or (bottom_tile < tile.full_height and bottom_tile - y2 <= margin)
    )


def touches_outer_edge(box: Box, tile: TileWindow, margin: float) -> bool:
    """Return True when a box touches the actual outer boundary of the full image."""
    x1, y1, x2, y2 = box
    return (
        x1 <= margin
        or y1 <= margin
        or tile.full_width - x2 <= margin
        or tile.full_height - y2 <= margin
    )


def _area(box: Box) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def _intersection(first: Box, second: Box) -> float:
    w = max(0.0, min(first[2], second[2]) - max(first[0], second[0]))
    h = max(0.0, min(first[3], second[3]) - max(first[1], second[1]))
    return w * h


def box_pair_iou(first: Box, second: Box) -> float:
    """Compute exact xyxy box IoU without external geometry dependencies."""
    inter = _intersection(first, second)
    if inter <= 0:
        return 0.0
    union = _area(first) + _area(second) - inter
    return inter / union if union > 0 else 0.0


def box_containment(candidate: Box, reference: Box) -> tuple[float, float]:
    """Return (share of smaller box inside larger box, larger/smaller area ratio)."""
    area_a, area_b = _area(candidate), _area(reference)
    if area_a <= 0 or area_b <= 0:
        return 0.0, 0.0
    smaller, larger = (area_a, area_b) if area_a <= area_b else (area_b, area_a)
    inter = _intersection(candidate, reference)
    return inter / smaller, larger / smaller


def _rank_key(candidate: RawCandidate) -> tuple[int, float, float, str]:
    # Prefer finer tile crops over coarse whole-image proposals, then higher score, then area.
    scale_rank = 0 if candidate.scale == "tile" else 1
    score = -(candidate.confidence if candidate.confidence is not None else -1.0)
    return (scale_rank, score, -_area(candidate.box), candidate.candidate_id)


def _match_duplicate(
    candidate: RawCandidate, kept: list[RawCandidate], policy: SelectionPolicy
) -> SuppressedCandidate | None:
    for retained in kept:
        if retained.label != candidate.label:
            # Never suppress across categories so parent/part hierarchies remain intact.
            continue
        iou = box_pair_iou(candidate.box, retained.box)
        if iou >= policy.nms_iou_threshold:
            return SuppressedCandidate(
                candidate_id=candidate.candidate_id,
                label=candidate.label,
                reason="nms_duplicate",
                retained_id=retained.candidate_id,
                detail=f"IoU={iou:.3f}",
            )
        if policy.containment_threshold is not None:
            share, ratio = box_containment(candidate.box, retained.box)
            if share >= policy.containment_threshold and ratio <= policy.containment_max_area_ratio:
                return SuppressedCandidate(
                    candidate_id=candidate.candidate_id,
                    label=candidate.label,
                    reason="containment_duplicate",
                    retained_id=retained.candidate_id,
                    detail=f"containment={share:.3f}; area_ratio={ratio:.2f}",
                )
    return None


def _unary_gate(item: RawCandidate, policy: SelectionPolicy) -> SuppressedCandidate | None:
    if item.confidence is not None and item.confidence < policy.min_confidence:
        return SuppressedCandidate(
            candidate_id=item.candidate_id,
            label=item.label,
            reason="low_confidence",
            detail=f"confidence={item.confidence:.3f}",
        )
    area = _area(item.box)
    if area < policy.min_box_area:
        return SuppressedCandidate(
            candidate_id=item.candidate_id,
            label=item.label,
            reason="small_area",
            detail=f"area={area:.2f}",
        )
    if policy.exclude_internal_edge and item.touches_internal_edge:
        return SuppressedCandidate(
            candidate_id=item.candidate_id,
            label=item.label,
            reason="internal_edge_truncated",
            detail=f"tile={item.tile_id}",
        )
    return None


def select_candidates(
    candidates: tuple[RawCandidate, ...] | list[RawCandidate],
    policy: SelectionPolicy,
) -> CandidateSelectionResult:
    """Apply auditable score, area, internal-edge, NMS and containment gates offline."""
    kept: list[RawCandidate] = []
    suppressed: list[SuppressedCandidate] = []
    drops = {
        "low_confidence": 0,
        "small_area": 0,
        "internal_edge_truncated": 0,
        "nms_duplicate": 0,
        "containment_duplicate": 0,
    }
    eligible: list[RawCandidate] = []
    for item in candidates:
        rejected = _unary_gate(item, policy)
        if rejected is not None:
            drops[rejected.reason] += 1
            suppressed.append(rejected)
        else:
            eligible.append(item)

    for candidate in sorted(eligible, key=_rank_key):
        duplicate = _match_duplicate(candidate, kept, policy)
        if duplicate is not None:
            drops[duplicate.reason] += 1
            suppressed.append(duplicate)
            continue
        kept.append(candidate)

    return CandidateSelectionResult(
        kept=tuple(kept),
        suppressed=tuple(suppressed),
        counts=SelectionGateCounts(raw_total=len(candidates), kept=len(kept), **drops),
    )


def audit_candidate_pool(
    candidates: tuple[RawCandidate, ...] | list[RawCandidate],
    policy: SelectionPolicy,
    thresholds: tuple[float, ...] = _DEFAULT_SWEEP,
) -> CandidatePoolAudit:
    """Run an offline sensitivity sweep across thresholds without spending model calls."""
    scores = [item.confidence for item in candidates if item.confidence is not None]
    sweep = tuple(
        ThresholdSweepPoint(
            min_confidence=cutoff,
            kept_count=result.counts.kept,
            suppressed_count=len(result.suppressed),
        )
        for cutoff in thresholds
        for result in (
            select_candidates(candidates, policy.model_copy(update={"min_confidence": cutoff})),
        )
    )
    return CandidatePoolAudit(
        raw_total=len(candidates),
        tile_count=len({item.tile_id for item in candidates}),
        score_min=min(scores) if scores else None,
        score_median=float(median(scores)) if scores else None,
        score_max=max(scores) if scores else None,
        sweep=sweep,
    )


def build_tiled_views(
    image: Image.Image, config: CloudModelConfig
) -> tuple[list[SentImage], tuple[TileWindow, ...]]:
    """Encode planned overlapping tiles (and optional mirrored whole view) for one cloud run."""
    if config.tiling is None:
        msg = "Tiled views require a TilingConfig"
        raise ValidationError(msg)
    tiles = plan_tiles(image.width, image.height, config.tiling)
    views = [encode_tile_view(image, tile, config.max_image_side) for tile in tiles]
    if config.cross_check:
        whole = TileWindow(
            tile_id="whole",
            x=0,
            y=0,
            width=image.width,
            height=image.height,
            full_width=image.width,
            full_height=image.height,
            scale="whole",
        )
        views.append(encode_tile_view(image, whole, config.max_image_side, mirrored=True))
    return views, tiles


def merge_with_candidates(
    tiles: tuple[TileWindow, ...],
    replies: list[ParsedReply | None],
    config: TilingConfig,
) -> tuple[ParsedReply | None, CandidateSelectionResult, tuple[RawCandidate, ...]]:
    """Merge complete primary coverage and retain the exact inputs to geometric selection."""
    primary = [reply for reply in replies[: len(tiles)] if reply is not None]
    if not tiles or len(primary) != len(tiles):
        empty = CandidateSelectionResult(counts=SelectionGateCounts(raw_total=0, kept=0))
        return None, empty, ()
    raw: list[RawCandidate] = []
    drops: list[tuple[str, str]] = []
    whole_labels: tuple[str, ...] | None = None
    whole_labels_conf: float | None = None
    counter = 0
    for tile, reply in zip(tiles, primary, strict=True):
        drops.extend(reply.drops)
        if tile.scale == "whole" and reply.labels is not None:
            whole_labels = reply.labels
            whole_labels_conf = reply.labels_confidence
        for det in reply.objects:
            counter += 1
            raw.append(
                RawCandidate(
                    candidate_id=f"cand-{counter:05d}",
                    label=det.label,
                    box=det.box,
                    confidence=det.confidence,
                    tile_id=tile.tile_id,
                    scale=tile.scale,
                    touches_internal_edge=touches_internal_edge(
                        det.box, tile, config.exclude_internal_edge_margin
                    ),
                    touches_outer_edge=touches_outer_edge(
                        det.box, tile, config.exclude_internal_edge_margin
                    ),
                )
            )
    selected = select_candidates(raw, SelectionPolicy.from_tiling(config))
    detections = tuple(Detection(item.label, item.box, item.confidence) for item in selected.kept)
    merged = ParsedReply(detections, whole_labels, whole_labels_conf, tuple(drops))
    return merged, selected, tuple(raw)


def merge_tiled_replies(
    tiles: tuple[TileWindow, ...],
    replies: list[ParsedReply | None],
    config: TilingConfig,
) -> tuple[ParsedReply | None, CandidateSelectionResult]:
    """Require complete primary coverage before merging detections and whole-image labels."""
    merged, selected, _ = merge_with_candidates(tiles, replies, config)
    return merged, selected


def prepare_cloud_views(
    image: Image.Image, config: CloudModelConfig
) -> tuple[list[SentImage], tuple[TileWindow, ...]]:
    """Build either standard whole-image views or overlapping tiled views for one cloud run."""
    if config.tiling is not None:
        return build_tiled_views(image, config)
    views = [encode_view(image, config.max_image_side)]
    if config.cross_check:
        views.append(encode_view(image, config.max_image_side, mirrored=True))
    return views, ()


def resolve_cloud_replies(
    config: CloudModelConfig,
    tiles: tuple[TileWindow, ...],
    parsed: list[ParsedReply | None],
) -> tuple[ParsedReply | None, ParsedReply | None]:
    """Return (primary_or_merged, mirrored) from parsed cloud replies."""
    if config.tiling is None:
        return parsed[0], (parsed[1] if len(parsed) > 1 else None)
    merged, _ = merge_tiled_replies(tiles, parsed, config.tiling)
    mirrored = parsed[len(tiles)] if len(parsed) > len(tiles) else None
    return merged, mirrored
