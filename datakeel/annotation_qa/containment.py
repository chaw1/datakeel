# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Flag same-annotator, same-label nested containment not already caught by high-IoU duplicates."""

from itertools import combinations
from typing import Protocol

from datakeel.annotation_qa.geometry import box_iou
from datakeel.annotation_qa.polygon_area import intersection_area, polygon_iou, signed_area
from datakeel.core.annotation_models import (
    AnnotationBox,
    AnnotationFinding,
    AnnotationPolygon,
    AnnotationRecord,
    FindingCode,
)

CONTAINMENT_THRESHOLD = 0.87
CONTAINMENT_MIN_AREA_RATIO = 1.1
CONTAINMENT_MAX_AREA_RATIO = 2.2
_DUPLICATE_IOU = 0.9


class _FindingBuilder(Protocol):
    def __call__(
        self,
        record: AnnotationRecord,
        code: FindingCode,
        reason: str,
        evidence: tuple[str, ...],
        key: str = "",
        related: tuple[str, ...] = (),
    ) -> AnnotationFinding: ...


def _box_area(box: AnnotationBox) -> float:
    return max(0.0, box.x2 - box.x1) * max(0.0, box.y2 - box.y1)


def _box_intersection(left: AnnotationBox, right: AnnotationBox) -> float:
    w = max(0.0, min(left.x2, right.x2) - max(left.x1, right.x1))
    h = max(0.0, min(left.y2, right.y2) - max(left.y1, right.y1))
    return w * h


def _box_containment_pairs(
    boxes: tuple[AnnotationBox, ...],
) -> list[tuple[int, int, float, float]]:
    hits: list[tuple[int, int, float, float]] = []
    for (i, left), (j, right) in combinations(enumerate(boxes), 2):
        if left.category != right.category or box_iou(left, right) >= _DUPLICATE_IOU:
            continue
        area_l, area_r = _box_area(left), _box_area(right)
        if area_l <= 0 or area_r <= 0:
            continue
        inner_idx, outer_idx, smaller, larger = (
            (i, j, area_l, area_r) if area_l <= area_r else (j, i, area_r, area_l)
        )
        share = _box_intersection(left, right) / smaller
        ratio = larger / smaller
        if (
            share >= CONTAINMENT_THRESHOLD
            and CONTAINMENT_MIN_AREA_RATIO <= ratio <= CONTAINMENT_MAX_AREA_RATIO
        ):
            hits.append((inner_idx, outer_idx, share, ratio))
    return hits


def _polygon_containment_pairs(
    polygons: tuple[AnnotationPolygon, ...],
) -> list[tuple[int, int, float, float]]:
    hits: list[tuple[int, int, float, float]] = []
    pts = [tuple((pt.x, pt.y) for pt in poly.points) for poly in polygons]
    areas = [abs(signed_area(p)) for p in pts]
    for (i, left), (j, right) in combinations(enumerate(polygons), 2):
        if left.category != right.category or areas[i] <= 0 or areas[j] <= 0:
            continue
        if polygon_iou(pts[i], pts[j]) >= _DUPLICATE_IOU:
            continue
        inner_idx, outer_idx, smaller, larger = (
            (i, j, areas[i], areas[j]) if areas[i] <= areas[j] else (j, i, areas[j], areas[i])
        )
        common = min(intersection_area(pts[i], pts[j]), smaller)
        share = common / smaller
        ratio = larger / smaller
        if (
            share >= CONTAINMENT_THRESHOLD
            and CONTAINMENT_MIN_AREA_RATIO <= ratio <= CONTAINMENT_MAX_AREA_RATIO
        ):
            hits.append((inner_idx, outer_idx, share, ratio))
    return hits


def containment_findings(
    item: AnnotationRecord,
    make_finding: _FindingBuilder,
) -> list[AnnotationFinding]:
    """Emit inside_larger_same_label findings for nested same-category boxes and polygons."""
    result: list[AnnotationFinding] = []
    seen_boxes: set[int] = set()
    boxes = item.boxes or ()
    for inner_idx, outer_idx, share, ratio in _box_containment_pairs(boxes):
        if inner_idx in seen_boxes:
            continue
        seen_boxes.add(inner_idx)
        evidence = (
            f"box[{inner_idx}] inside box[{outer_idx}] ({boxes[inner_idx].category}); "
            f"containment={share:.3f}; area_ratio={ratio:.2f}"
        )
        result.append(
            make_finding(
                item,
                "inside_larger_same_label",
                "Same-label box lies mostly inside a larger sibling box; review for duplicate",
                (evidence,),
                key=f"box:{inner_idx}",
            )
        )

    seen_polys: set[int] = set()
    polygons = item.polygons or ()
    for inner_idx, outer_idx, share, ratio in _polygon_containment_pairs(polygons):
        if inner_idx in seen_polys:
            continue
        seen_polys.add(inner_idx)
        evidence = (
            f"polygon[{inner_idx}] inside polygon[{outer_idx}] ({polygons[inner_idx].category}); "
            f"containment={share:.3f}; area_ratio={ratio:.2f}"
        )
        result.append(
            make_finding(
                item,
                "inside_larger_same_label",
                "Same-label polygon lies mostly inside a larger sibling polygon; review",
                (evidence,),
                key=f"polygon:{inner_idx}",
            )
        )
    return result
