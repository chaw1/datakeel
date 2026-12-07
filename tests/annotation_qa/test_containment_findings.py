# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Verify inside_larger_same_label geometric containment findings for boxes and polygons."""

from datakeel.annotation_qa import find_suspicions
from datakeel.annotation_qa.risk_scoring import finding_reason
from datakeel.core.annotation_models import (
    AnnotationBatch,
    AnnotationBox,
    AnnotationPoint,
    AnnotationPolygon,
    AnnotationRecord,
)


def _rect_poly(category: str, x1: float, y1: float, x2: float, y2: float) -> AnnotationPolygon:
    return AnnotationPolygon(
        category=category,
        points=(
            AnnotationPoint(x=x1, y=y1),
            AnnotationPoint(x=x2, y=y1),
            AnnotationPoint(x=x2, y=y2),
            AnnotationPoint(x=x1, y=y2),
        ),
    )


def test_box_containment_flags_nested_same_label_without_double_counting_high_iou() -> None:
    """Nested same-label boxes (IoU < 0.9, >=87% share, <=2.2x) emit inside_larger_same_label."""
    record = AnnotationRecord(
        sample_id="s-1",
        annotator_id="ann-a",
        image_width=200,
        image_height=200,
        boxes=(
            # Inner box (area 1600) inside outer box (area 2400 -> ratio 1.5, IoU 0.667, share 1.0)
            AnnotationBox(category="kernel", x1=10, y1=10, x2=50, y2=50),
            AnnotationBox(category="kernel", x1=10, y1=10, x2=70, y2=50),
            # Different category wrapping both must NOT trigger same-label containment.
            AnnotationBox(category="ear", x1=5, y1=5, x2=75, y2=55),
            # Huge same-label container (>2.2x ratio) must NOT trigger (preserves genuine nesting).
            AnnotationBox(category="kernel", x1=0, y1=0, x2=180, y2=180),
        ),
    )
    findings = find_suspicions(AnnotationBatch(annotations=(record,)))
    codes = [item.code for item in findings]
    assert codes == ["inside_larger_same_label"]
    reason = finding_reason(findings[0], record, {"kernel": "玉米粒"})
    assert reason.code == "inside_larger_same_label"
    assert reason.weight == 0.45
    assert reason.objects[0].kind == "box"
    assert reason.objects[0].index == 0
    assert "同类标注内部" in reason.message_zh


def test_high_iou_duplicate_box_stays_duplicate_bbox_only() -> None:
    """Near-identical boxes (IoU >= 0.9) emit duplicate_bbox without containment duplication."""
    record = AnnotationRecord(
        sample_id="s-2",
        annotator_id="ann-a",
        image_width=200,
        image_height=200,
        boxes=(
            AnnotationBox(category="kernel", x1=20, y1=20, x2=120, y2=120),
            AnnotationBox(category="kernel", x1=21, y1=21, x2=120, y2=120),
        ),
    )
    findings = find_suspicions(AnnotationBatch(annotations=(record,)))
    assert [item.code for item in findings] == ["duplicate_bbox"]


def test_polygon_containment_flags_nested_same_label_polygon() -> None:
    """Nested same-label polygons emit inside_larger_same_label with polygon jump-to ref."""
    record = AnnotationRecord(
        sample_id="s-3",
        annotator_id="ann-a",
        image_width=200,
        image_height=200,
        polygons=(
            _rect_poly("cell", 20, 20, 60, 60),
            _rect_poly("cell", 20, 20, 80, 60),
            _rect_poly("tissue", 10, 10, 90, 70),
        ),
    )
    findings = find_suspicions(AnnotationBatch(annotations=(record,)))
    assert [item.code for item in findings] == ["inside_larger_same_label"]
    reason = finding_reason(findings[0], record)
    assert reason.objects[0].kind == "polygon"
    assert reason.objects[0].index == 0
