# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Compare only the annotation fields relevant to a rule, without copying their values."""

from collections import Counter

from datakeel.annotation_qa.findings import box_is_valid, span_is_valid
from datakeel.core.annotation_models import (
    AnnotationBatch,
    AnnotationFinding,
    AnnotationRecord,
    FindingCode,
)
from datakeel.core.annotation_precedents import AnnotationField

_SHAPES: dict[str, AnnotationField] = {"box": "boxes", "polygon": "polygons"}
_CATEGORIES: dict[str, AnnotationField] = {"label": "labels", "box": "boxes", "span": "spans"}
_ADVICE: dict[FindingCode, tuple[str, str]] = {
    "invalid_span": (
        "Check that the start is nonnegative and the exclusive end is later and within the text.",
        "核对起点是否非负、右开区间的终点是否大于起点且未超过文本长度。",
    ),
    "invalid_bbox": (
        "Check corner order, positive width and height, and bounds on the upright image.",
        "对照摆正后的图片核查角点顺序、宽高和边界。",
    ),
    "multilabel_conflict": (
        "Check the allowed label combinations and whether multiple labels apply here.",
        "核对标签互斥规则和当前样本是否允许多选。",
    ),
    "minority_label": (
        "Review the original sample and label definitions before considering the majority vote.",
        "先核对原样本和标签定义。多数意见仅供参考。",
    ),
    "rare_category": (
        "Compare the category with the vocabulary and check for a genuine rare example.",
        "对照词表核查拼写并确认是否属于真实的稀有类别。",
    ),
    "bbox_missing": ("Check for a missed object or valid occlusion.", "检查有无漏标或遮挡。"),
    "bbox_extra": (
        "Check whether this box covers a distinct object in scope.",
        "核对框中是否有应标注的独立对象。",
    ),
    "bbox_size_outlier": (
        "Compare object scale, crop and image resolution before adjusting the box.",
        "检查物体尺度、裁剪范围和图像分辨率后再判断框的大小。",
    ),
    "bbox_aspect_outlier": (
        "Check perspective, object shape and box corners.",
        "核对拍摄视角、目标形状和框的角点。",
    ),
    "duplicate_bbox": (
        "Check whether the overlapping boxes describe distinct objects.",
        "检查重合框是否分别对应多个不同对象。",
    ),
    "inside_larger_same_label": (
        "Check for a separate instance or a part allowed by the annotation policy.",
        "核对是否为独立实例或规范允许标注的局部。",
    ),
    "bbox_category_minority": (
        "Check the object against category definitions and neighboring boxes.",
        "结合类别定义和邻近框复核框内对象。",
    ),
    "span_category_minority": (
        "Check the category definition against the surrounding text.",
        "结合上下文和类别定义复核片段类别。",
    ),
    "span_boundary_minority": (
        "Check punctuation, whitespace and the span boundary convention.",
        "核对标点、空格和片段边界约定。",
    ),
    "span_length_outlier": (
        "Read surrounding text and check whether the full phrase belongs in this span.",
        "结合上下文确认是否应包含整个短语。",
    ),
    "span_missing": ("Check whether a relevant phrase was skipped.", "检查有无漏标的短语。"),
    "span_extra": ("Check whether this phrase is in scope.", "核对该短语是否属于标注范围。"),
    "duplicate_span": (
        "Check whether overlapping spans have distinct meanings.",
        "检查重合片段是否具有不同含义。",
    ),
}


def advice(code: FindingCode) -> tuple[str, str]:
    """Return fixed guidance independent of reviewer text and sample metadata."""
    return _ADVICE[code]


def same_policy(a: AnnotationBatch, b: AnnotationBatch) -> bool:
    """Match review settings across tasks. Duplicate links belong to a specific sample panel."""
    return (
        a.exclusive_label_groups == b.exclusive_label_groups
        and a.label_mode == b.label_mode
        and a.iou_threshold == b.iou_threshold
        and a.outlier_policy == b.outlier_policy
        and a.keypoint_schema == b.keypoint_schema
    )


def rule_field(item: AnnotationFinding) -> AnnotationField | None:
    """Keep cross-sample rules out and separate shape families sharing a rule code."""
    code = item.code
    if item.related_sample_ids or code not in _ADVICE:
        return None
    if code == "inside_larger_same_label":
        prefix = item.evidence[0].partition("[")[0] if item.evidence else ""
        return _SHAPES.get(prefix)
    if code == "rare_category":
        noun = item.evidence[0].partition("=")[0] if item.evidence else ""
        return _CATEGORIES.get(noun)
    if "bbox" in code:
        return "boxes"
    if "span" in code:
        return "spans"
    return "labels"


def _boxes_changed(a: AnnotationRecord, b: AnnotationRecord, code: FindingCode) -> bool:
    if a.boxes is None or b.boxes is None:
        return False
    if code in {"rare_category", "bbox_category_minority"}:
        return Counter(x.category for x in a.boxes) != Counter(x.category for x in b.boxes)
    if code == "invalid_bbox" and (
        not any(not box_is_valid(a, box) for box in a.boxes)
        or not b.boxes
        or not all(box_is_valid(b, box) for box in b.boxes)
    ):
        return False
    return Counter((x.x1, x.y1, x.x2, x.y2) for x in a.boxes) != Counter(
        (x.x1, x.y1, x.x2, x.y2) for x in b.boxes
    )


def _spans_changed(a: AnnotationRecord, b: AnnotationRecord, code: FindingCode) -> bool:
    if a.spans is None or b.spans is None:
        return False
    if code in {"rare_category", "span_category_minority"}:
        return Counter(x.category for x in a.spans) != Counter(x.category for x in b.spans)
    if code == "invalid_span" and (
        not any(not span_is_valid(a, span) for span in a.spans)
        or not b.spans
        or not all(span_is_valid(b, span) for span in b.spans)
    ):
        return False
    return Counter((x.start, x.end) for x in a.spans) != Counter((x.start, x.end) for x in b.spans)


def changed_field(
    a: AnnotationRecord, b: AnnotationRecord, code: FindingCode, field: AnnotationField
) -> bool:
    """Require comparable source bounds and ignore attribute edits, reordering and removals."""
    if field in {"boxes", "polygons"} and (a.image_width, a.image_height) != (
        b.image_width,
        b.image_height,
    ):
        return False
    if field == "boxes":
        return _boxes_changed(a, b, code)
    if field == "spans":
        return a.text_length == b.text_length and _spans_changed(a, b, code)
    if field == "polygons":
        if a.polygons is None or b.polygons is None:
            return False
        return Counter(p.points for p in a.polygons) != Counter(p.points for p in b.polygons)
    return a.labels is not None and b.labels is not None and set(a.labels) != set(b.labels)
