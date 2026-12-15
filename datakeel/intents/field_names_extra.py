# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Additional bilingual field and enum labels merged into field_names."""

EXTRA_MORE_LABELS: dict[str, tuple[str, str]] = {
    "review_sample_rate": ("审核抽检比例", "review sampling rate"),
    "confidence_high": ("高置信门槛", "high-confidence threshold"),
    "confidence_low": ("低置信门槛", "low-confidence threshold"),
    "template_version": ("模板版本", "template version"),
    "transfers": ("返工改派", "rework handovers"),
    "object_confidences": ("逐个对象的置信度", "per-object confidence"),
    "confidence_tier": ("置信度分档", "confidence tier"),
    "window": ("统计时间范围", "time window"),
    "days": ("最近天数", "recent days"),
    "since": ("起始时间", "start time"),
    "until": ("截止时间", "end time"),
    "file_id": ("文件编号", "file ID"),
    "crops": ("局部裁切区域", "crop regions"),
    "boxes": ("标注框", "boxes"),
    "polygons": ("多边形标注", "polygons"),
}

EXTRA_ENUM_LABELS: dict[str, tuple[str, str]] = {
    "side_by_side": ("原图与叠加并排", "side-by-side raw and overlay"),
    "blind_source": ("盲审原图模式", "blind raw source"),
    "minority_label": ("少数意见标签", "minority label"),
    "near_duplicate_conflict": ("近重复样本标注冲突", "near-duplicate label conflict"),
    "bbox_size_outlier": ("标注框大小异常", "box size outlier"),
    "bbox_aspect_outlier": ("标注框宽高比异常", "box aspect ratio outlier"),
    "invalid_bbox": ("无效标注框", "invalid box"),
    "multilabel_conflict": ("多标签冲突", "multi-label conflict"),
    "invalid_span": ("无效文本片段", "invalid text span"),
    "bbox_category_minority": ("少数意见框类别", "minority box category"),
    "bbox_missing": ("疑似漏标框", "possibly missing box"),
    "bbox_extra": ("疑似多标框", "possibly extra box"),
    "duplicate_bbox": ("重复标注框", "duplicate box"),
    "inside_larger_same_label": ("同类嵌套标注", "nested same-class annotation"),
    "span_category_minority": ("少数意见片段类别", "minority span category"),
    "span_boundary_minority": ("少数意见片段边界", "minority span boundary"),
    "span_missing": ("疑似漏标文本片段", "possibly missing text span"),
    "span_extra": ("疑似多标文本片段", "possibly extra text span"),
    "duplicate_span": ("重复文本片段", "duplicate text span"),
    "span_length_outlier": ("文本片段长度异常", "text span length outlier"),
    "rare_category": ("罕见类别", "rare category"),
    "today": ("今天", "today"),
    "this_week": ("本周", "this week"),
    "last_week": ("上周", "last week"),
    "this_month": ("本月", "this month"),
    "last_7_days": ("最近 7 天", "last 7 days"),
    "last_30_days": ("最近 30 天", "last 30 days"),
    "all_time": ("全部时间", "all time"),
    "custom": ("自定义时间段", "custom period"),
}
