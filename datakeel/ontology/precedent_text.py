# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Present cited examples and contrary observations without copying arbitrary reviewer text."""

from datakeel.core.annotation_precedents import AnnotationPrecedent, AnnotationPrecedents
from datakeel.core.production_precedents import ProductionPrecedents

_QA_STATUS = {
    "no_version": ("No saved version", "暂无已保存版本"),
    "no_batch": ("No batch on this version", "本版本暂无标注批次"),
    "ambiguous": ("Ambiguous batch order", "无法确定最新批次"),
    "no_findings": ("No matching current findings", "当前没有符合筛选条件的疑点"),
    "no_match": ("No comparable repair found", "未找到可比的返工记录"),
    "matched": ("Comparable repairs found", "找到可比的返工记录"),
}
_CHECK = {
    "defective": ("previous sample marked defective", "旧样本抽检不合格"),
    "not_defective": ("previous sample marked nondefective", "旧样本抽检合格"),
    "conflicting": ("previous inspections disagree", "旧样本抽检结论有分歧"),
    "not_inspected": ("no prior inspection found", "未找到返工前的抽检记录"),
}
_PRODUCTION = {
    "no_model_draft": ("No editable model draft", "当前任务没有可编辑的模型草稿"),
    "unsupported": ("No comparable draft objects", "没有可比的草稿对象"),
    "no_match": ("No comparable independent review", "未找到可比的独立审核记录"),
    "unchanged_only": ("Unchanged references only", "可比记录均未改动"),
    "matched": ("Reviewed edits found", "找到经审核的人工修改"),
    "conflicting": ("Counts changed in both directions", "同类数量既有增加也有减少"),
}
_CHANGE = {
    "increased": "数量增加",
    "decreased": "数量减少",
    "geometry": "边界变动",
    "attributes": "属性变动",
    "unchanged": "未改动",
}
_KIND = {"box": "框", "polygon": "多边形", "span": "文本片段", "label": "分类标签"}


def _plain(value: str | None) -> str:
    """Keep terminal control and bidirectional override characters out of the rendering."""
    return "".join(c for c in (value or "-") if c.isprintable())[:128]


def _case(item: AnnotationPrecedent, *, zh: bool) -> str:
    when = (
        ("same rework", "本轮返工")
        if item.timing == "same_rework"
        else ("earlier rework", "历史返工")
    )
    header = f"{item.code} · {when[int(zh)]} · {_CHECK[item.inspection_status][int(zh)]}"
    source = f"{_plain(item.previous_batch_id)} → {_plain(item.reworked_batch_id)}"
    receipts = ", ".join(_plain(key) for key in item.inspection_ids)
    if receipts:
        source += f"  抽检 {receipts}" if zh else f"  Inspection {receipts}"
    current = _plain(item.sample_id)
    previous = _plain(item.previous_sample_id)
    if zh:
        return (
            f"{header}\n当前样本 {current}  参考样本 {previous}\n"
            f"批次 {source}\n旧记录修改后该疑点消失。{item.advice_zh}"
        )
    return (
        f"{header}\nCurrent sample {current}  Previous sample {previous}\n"
        f"Batches {source}\nThe earlier finding disappeared after an edit. {item.advice}"
    )


def annotation_text(result: AnnotationPrecedents, *, zh: bool) -> str:
    """Describe which revision the example came from and how to verify this suspicion."""
    batch = _plain(result.batch_id)
    version = _plain(result.version_id)
    lines = [
        f"版本 {version}  当前批次 {batch}" if zh else f"Version {version}  Current batch {batch}",
        _QA_STATUS[result.status][int(zh)],
        f"疑点 {result.finding_count}  有先例 {result.match_count}  展示 {len(result.matches)}"
        if zh
        else (
            f"Findings {result.finding_count}  Matched {result.match_count}  "
            f"Shown {len(result.matches)}"
        ),
        *(_case(item, zh=zh) for item in result.matches),
    ]
    if result.counterexample_codes:
        label = "存在抽检合格的反例" if zh else "Nondefective counterexamples"
        lines.append(f"{label}  {', '.join(result.counterexample_codes)}")
    if result.conflicting_codes:
        label = "有相互冲突的抽检记录" if zh else "Conflicting inspections"
        lines.append(f"{label}  {', '.join(result.conflicting_codes)}")
    if result.history_truncated:
        lines.append("仅使用部分历史记录。" if zh else "History is incomplete.")
    lines.append(
        "抽检结论只针对旧样本。请独立复核当前疑点。勿直接套用旧标注。"
        if zh
        else "Inspection applies to the old sample only. Review the current sample independently."
    )
    return "\n".join(lines)


def production_text(result: ProductionPrecedents, *, zh: bool) -> str:
    """Show both changed and unchanged human references for the current draft."""
    task, draft = _plain(result.task_id), _plain(result.revision_id)
    lines = [
        f"任务 {task}  当前草稿 {draft}" if zh else f"Task {task}  Current draft {draft}",
        _PRODUCTION[result.status][int(zh)],
        f"人工改动 {result.changed_tasks} 项  未改动 {result.unchanged_tasks} 项"
        if zh
        else f"Changed tasks {result.changed_tasks}  Unchanged tasks {result.unchanged_tasks}",
    ]
    for example in result.examples:
        change = _CHANGE[example.change] if zh else example.change
        kind = _KIND[example.kind] if zh else example.kind
        label = "审核记录" if zh else "Review"
        lines.append(
            f"{kind} · {_plain(example.category)} · {change} "
            f"{example.before_count} → {example.after_count}  {label} {_plain(example.review_id)}"
        )
    lines.append(
        "请复核当前样本的类别、数量和边界。勿直接套用旧修改。"
        if zh
        else "Check the current category, count and boundaries. Do not copy an earlier edit."
    )
    return "\n".join(lines)
