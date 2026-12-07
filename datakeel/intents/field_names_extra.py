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
    "today": ("今天", "today"),
    "this_week": ("本周", "this week"),
    "last_week": ("上周", "last week"),
    "this_month": ("本月", "this month"),
    "last_7_days": ("最近 7 天", "last 7 days"),
    "last_30_days": ("最近 30 天", "last 30 days"),
    "all_time": ("全部时间", "all time"),
    "custom": ("自定义时间段", "custom period"),
}
