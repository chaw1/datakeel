# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Pure-Python/NumPy COCO polygon and RLE (uncompressed & LEB128) segmentation decoding."""

from __future__ import annotations

import math
from collections import defaultdict
from typing import TYPE_CHECKING

import numpy as np

from datakeel.core.annotation_models import AnnotationBox, AnnotationPoint, AnnotationPolygon
from datakeel.core.errors import ValidationError

if TYPE_CHECKING:
    from collections.abc import Iterator

    from pydantic import JsonValue

MAX_MASK_PIXELS = 16 * 1024 * 1024
BOUNDS_TOLERANCE = 1e-7
_MIN_POLYGON_POINTS = 3
_MIN_FLAT_COORDS = 6
_DELTA_INDEX = 2
_CONTINUATION_BIT = 0x20
_SIGN_BIT = 0x10
_DATA_MASK = 0x1F
_ASCII_OFFSET = 48
_MIN_COMPONENT_AREA = 1.0
_MAX_POLYGONS_PER_MASK = 64


def _decode_leb128_counts(encoded: str) -> list[int]:
    counts: list[int] = []
    pos = 0
    length = len(encoded)
    while pos < length:
        value = 0
        shift = 0
        more = True
        last_byte = 0
        while more:
            if pos >= length:
                msg = "Truncated COCO compressed RLE counts string"
                raise ValidationError(msg)
            last_byte = ord(encoded[pos]) - _ASCII_OFFSET
            if last_byte < 0 or last_byte > 0x3F:  # noqa: PLR2004  # 6-bit COCO alphabet
                msg = "Invalid character in COCO compressed RLE counts string"
                raise ValidationError(msg)
            value |= (last_byte & _DATA_MASK) << shift
            more = bool(last_byte & _CONTINUATION_BIT)
            pos += 1
            shift += 5
        if last_byte & _SIGN_BIT:
            value |= -1 << shift
        if len(counts) > _DELTA_INDEX:
            value += counts[-2]
        if value < 0:
            msg = "COCO compressed RLE decoded a negative run length"
            raise ValidationError(msg)
        counts.append(value)
    return counts


def encode_coco_rle(mask: np.ndarray) -> dict[str, JsonValue]:
    """Encode a 2D binary mask into standard COCO compressed LEB128 RLE (column-major)."""
    if mask.ndim != 2:  # noqa: PLR2004  # 2D binary mask
        msg = "Mask must be a 2D array"
        raise ValidationError(msg)
    height, width = int(mask.shape[0]), int(mask.shape[1])
    flat = (mask.astype(bool)).ravel(order="F")
    counts: list[int] = []
    current = False
    run = 0
    for pixel in flat:
        if bool(pixel) == current:
            run += 1
        else:
            counts.append(run)
            current = not current
            run = 1
    counts.append(run)
    chars: list[str] = []
    for index, raw_val in enumerate(counts):
        val = raw_val - counts[index - 2] if index > _DELTA_INDEX else raw_val
        while True:
            chunk = val & _DATA_MASK
            val >>= 5
            more = (val != -1) if (chunk & _SIGN_BIT) else (val != 0)
            if more:
                chunk |= _CONTINUATION_BIT
            chars.append(chr(chunk + _ASCII_OFFSET))
            if not more:
                break
    return {"size": [height, width], "counts": "".join(chars)}


def _parse_rle_size(size: JsonValue) -> tuple[int, int]:
    if not isinstance(size, list) or len(size) != 2:  # noqa: PLR2004
        msg = "COCO RLE requires positive integer size [height, width]"
        raise ValidationError(msg)
    dims: list[int] = []
    for item in size:
        if isinstance(item, bool) or not isinstance(item, int) or item <= 0:
            msg = "COCO RLE requires positive integer size [height, width]"
            raise ValidationError(msg)
        dims.append(item)
    return dims[0], dims[1]


def _parse_rle_counts(counts_raw: JsonValue) -> list[int]:
    if isinstance(counts_raw, str):
        return _decode_leb128_counts(counts_raw)
    if isinstance(counts_raw, list):
        counts: list[int] = []
        for item in counts_raw:
            if isinstance(item, bool) or not isinstance(item, int) or item < 0:
                msg = "COCO RLE counts must be a compressed string or nonnegative integer list"
                raise ValidationError(msg)
            counts.append(item)
        return counts
    msg = "COCO RLE counts must be a compressed string or nonnegative integer list"
    raise ValidationError(msg)


def decode_coco_rle(
    rle: dict[str, JsonValue],
    expected_size: tuple[int, int] | None = None,
) -> np.ndarray:
    """Decode uncompressed or LEB128 compressed COCO RLE into a 2D boolean mask (H, W)."""
    height, width = _parse_rle_size(rle.get("size"))
    if expected_size is not None and (height, width) != expected_size:
        exp_h, exp_w = expected_size
        msg = f"COCO RLE size {height}x{width} does not match image {exp_h}x{exp_w}"
        raise ValidationError(msg)
    total_pixels = height * width
    if total_pixels > MAX_MASK_PIXELS:
        msg = "COCO RLE mask exceeds maximum allowed pixel count"
        raise ValidationError(msg)
    counts = _parse_rle_counts(rle.get("counts"))
    if sum(counts) != total_pixels:
        msg = "COCO RLE run lengths do not sum to height * width"
        raise ValidationError(msg)
    flat = np.zeros(total_pixels, dtype=np.bool_)
    cursor = 0
    for idx, run in enumerate(counts):
        if idx % 2 == 1 and run > 0:
            flat[cursor : cursor + run] = True
        cursor += run
    return flat.reshape((height, width), order="F")


def _signed_area_y_down(points: list[tuple[float, float]]) -> float:
    twice_area = sum(points[i - 1][0] * y - x * points[i - 1][1] for i, (x, y) in enumerate(points))
    return twice_area / 2.0


def _remove_collinear(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if len(points) <= _MIN_POLYGON_POINTS:
        return points
    kept: list[tuple[float, float]] = []
    n = len(points)
    for i in range(n):
        ax, ay = points[i - 1]
        bx, by = points[i]
        cx, cy = points[(i + 1) % n]
        if (bx - ax) * (cy - by) != (by - ay) * (cx - bx):
            kept.append((bx, by))
    return kept if len(kept) >= _MIN_POLYGON_POINTS else points


def _rdp_open(points: list[tuple[float, float]], epsilon: float) -> list[tuple[float, float]]:
    if len(points) <= 2 or epsilon <= 0:  # noqa: PLR2004
        return points
    start, end = points[0], points[-1]
    dx, dy = end[0] - start[0], end[1] - start[1]
    denom = math.hypot(dx, dy)
    best_dist = -1.0
    best_idx = 0
    for idx in range(1, len(points) - 1):
        px, py = points[idx]
        dist = (
            math.hypot(px - start[0], py - start[1])
            if denom == 0
            else abs(dy * px - dx * py + end[0] * start[1] - end[1] * start[0]) / denom
        )
        if dist > best_dist:
            best_dist = dist
            best_idx = idx
    if best_dist > epsilon:
        left = _rdp_open(points[: best_idx + 1], epsilon)
        right = _rdp_open(points[best_idx:], epsilon)
        return [*left[:-1], *right]
    return [start, end]


def _simplify_closed(
    points: list[tuple[float, float]], epsilon: float
) -> list[tuple[float, float]]:
    cleaned = _remove_collinear(points)
    if len(cleaned) <= _MIN_POLYGON_POINTS or epsilon <= 0:
        return cleaned
    # Split at the farthest vertex from index 0 to keep closed-loop RDP symmetric.
    p0 = cleaned[0]
    far = max(
        range(1, len(cleaned)),
        key=lambda i: (cleaned[i][0] - p0[0]) ** 2 + (cleaned[i][1] - p0[1]) ** 2,
    )
    first = _rdp_open(cleaned[: far + 1], epsilon)
    second = _rdp_open([*cleaned[far:], p0], epsilon)
    merged = [*first[:-1], *second[:-1]]
    return merged if len(merged) >= _MIN_POLYGON_POINTS else cleaned


def _boundary_edges(mask: np.ndarray) -> dict[tuple[int, int], list[tuple[int, int]]]:
    """Collect directed clockwise outer boundary unit edges around foreground pixels."""
    padded = np.pad(mask.astype(np.bool_), 1, mode="constant", constant_values=False)
    fg = padded[1:-1, 1:-1]
    edges: defaultdict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
    for r, c in np.argwhere(fg & ~padded[:-2, 1:-1]):
        edges[int(c), int(r)].append((int(c + 1), int(r)))
    for r, c in np.argwhere(fg & ~padded[1:-1, 2:]):
        edges[int(c + 1), int(r)].append((int(c + 1), int(r + 1)))
    for r, c in np.argwhere(fg & ~padded[2:, 1:-1]):
        edges[int(c + 1), int(r + 1)].append((int(c), int(r + 1)))
    for r, c in np.argwhere(fg & ~padded[1:-1, :-2]):
        edges[int(c), int(r + 1)].append((int(c), int(r)))
    return edges


def _boundary_rings(mask: np.ndarray) -> Iterator[list[tuple[float, float]]]:
    edges = _boundary_edges(mask)
    for start in sorted(edges):
        path: dict[tuple[int, int], None] = {}
        curr = start
        while options := edges[curr]:
            if len(options) > 1 and path:
                # Turn right in screen coordinates to stay on the same foreground pixel.
                prev = next(reversed(path))
                dx, dy = curr[0] - prev[0], curr[1] - prev[1]
                nxt = (curr[0] - dy, curr[1] + dx)
                options.remove(nxt)
            else:
                nxt = options.pop()
            path[curr] = None
            curr = nxt
            if curr in path:
                # A hole touching the exterior at one corner closes a separate ring.
                ring: list[tuple[float, float]] = []
                while curr in path:
                    (x, y), _ = path.popitem()
                    ring.append((float(x), float(y)))
                yield ring[::-1]


def mask_to_polygons(
    mask: np.ndarray,
    *,
    epsilon: float = 1.0,
    min_area: float = _MIN_COMPONENT_AREA,
    max_polygons: int = _MAX_POLYGONS_PER_MASK,
) -> tuple[tuple[tuple[float, float], ...], ...]:
    """Extract every eligible exterior or reject the mask if it exceeds the component limit."""
    loops: list[tuple[float, tuple[tuple[float, float], ...]]] = []
    for ring in _boundary_rings(mask):
        area = _signed_area_y_down(ring)
        if area < min_area:  # Holes have negative area in screen coordinates.
            continue
        if len(loops) >= max_polygons:
            msg = f"COCO RLE mask exceeds the limit of {max_polygons} exterior polygons"
            raise ValidationError(msg)
        simplified = _simplify_closed(ring, epsilon)
        if _signed_area_y_down(simplified) < min_area:
            simplified = _remove_collinear(ring)
        loops.append((area, tuple(simplified)))
    loops.sort(key=lambda item: (-item[0], item[1][0]))
    return tuple(poly for _, poly in loops)


def _validate_polygon_coords(
    coords: list[JsonValue], category: str, width: float, height: float
) -> AnnotationPolygon:
    if len(coords) < _MIN_FLAT_COORDS or len(coords) % 2 != 0:
        msg = "COCO polygon requires at least three finite (x, y) coordinate pairs"
        raise ValidationError(msg)
    numbers: list[float] = []
    for item in coords:
        if isinstance(item, bool) or not isinstance(item, int | float) or not math.isfinite(item):
            msg = "COCO polygon coordinates must be finite numbers"
            raise ValidationError(msg)
        numbers.append(float(item))
    points: list[AnnotationPoint] = []
    for i in range(0, len(numbers), 2):
        x, y = numbers[i], numbers[i + 1]
        if (
            x < -BOUNDS_TOLERANCE
            or y < -BOUNDS_TOLERANCE
            or x > width + BOUNDS_TOLERANCE
            or y > height + BOUNDS_TOLERANCE
        ):
            msg = "COCO polygon vertex is outside image bounds"
            raise ValidationError(msg)
        points.append(AnnotationPoint(x=min(max(0.0, x), width), y=min(max(0.0, y), height)))
    if len(points) > _MIN_POLYGON_POINTS and points[0] == points[-1]:
        points = points[:-1]
    if (
        len(points) < _MIN_POLYGON_POINTS
        or abs(_signed_area_y_down([(p.x, p.y) for p in points])) <= 0
    ):
        msg = "COCO polygon must have positive area and at least three distinct vertices"
        raise ValidationError(msg)
    return AnnotationPolygon(category=category, points=tuple(points))


def parse_coco_segmentation(
    segmentation: JsonValue, category: str, width: float, height: float
) -> tuple[AnnotationPolygon, ...]:
    """Parse COCO polygon lists or uncompressed/compressed RLE into validated AnnotationPolygons."""
    if isinstance(segmentation, list):
        polygons: list[AnnotationPolygon] = []
        for ring in segmentation:
            if not isinstance(ring, list):
                msg = "COCO polygon segmentation must be a list of coordinate rings"
                raise ValidationError(msg)
            polygons.append(_validate_polygon_coords(ring, category, width, height))
        return tuple(polygons)
    if isinstance(segmentation, dict):
        expected = (round(height), round(width))
        mask = decode_coco_rle(segmentation, expected_size=expected)
        extracted = mask_to_polygons(mask)
        if not extracted:
            msg = "COCO RLE mask contains no foreground polygon"
            raise ValidationError(msg)
        return tuple(
            AnnotationPolygon(
                category=category,
                points=tuple(AnnotationPoint(x=px, y=py) for px, py in ring),
            )
            for ring in extracted
        )
    msg = "COCO segmentation must be a polygon list or RLE object"
    raise ValidationError(msg)


def validated_box(
    category: str, coordinates: tuple[float, float, float, float], width: float, height: float
) -> AnnotationBox:
    """Validate one COCO/YOLO xywh box against image bounds with tight float tolerance."""
    x, y, box_width, box_height = coordinates
    x1, y1 = max(0.0, x), max(0.0, y)
    x2, y2 = min(width, x + box_width), min(height, y + box_height)
    if not all(math.isfinite(value) for value in coordinates) or (
        min(x, y) < -BOUNDS_TOLERANCE
        or min(box_width, box_height) <= 0
        or x + box_width > width + BOUNDS_TOLERANCE
        or y + box_height > height + BOUNDS_TOLERANCE
        or x1 >= x2
        or y1 >= y2
    ):
        msg = "Prediction box is outside image bounds or has no positive area"
        raise ValidationError(msg)
    return AnnotationBox(category=category, x1=x1, y1=y1, x2=x2, y2=y2)


def extract_coco_shapes(
    items: list[tuple[str, tuple[float, float, float, float] | None, JsonValue, float]],
    width: float,
    height: float,
    allowed_kinds: frozenset[str],
) -> tuple[
    tuple[AnnotationBox, ...] | None,
    tuple[AnnotationPolygon, ...] | None,
    tuple[float, ...],
]:
    """Build boxes and/or polygons plus canonical-order confidences from COCO annotations."""
    boxes: list[AnnotationBox] = []
    box_scores: list[float] = []
    polygons: list[AnnotationPolygon] = []
    poly_scores: list[float] = []
    for index, (category, bbox, segmentation, score) in enumerate(items, 1):
        before = len(boxes) + len(polygons)
        if "box" in allowed_kinds and bbox is not None:
            boxes.append(validated_box(category, bbox, width, height))
            box_scores.append(score)
        if "polygon" in allowed_kinds and segmentation is not None:
            parsed_polys = parse_coco_segmentation(segmentation, category, width, height)
            polygons.extend(parsed_polys)
            poly_scores.extend([score] * len(parsed_polys))
        if len(boxes) + len(polygons) == before:
            msg = f"COCO annotation {index} has no supported box or nonempty segmentation"
            raise ValidationError(msg)
    if not items:
        msg = "Prediction image contains no supported boxes or segmentation annotations"
        raise ValidationError(msg)
    return tuple(boxes) or None, tuple(polygons) or None, tuple(box_scores + poly_scores)
