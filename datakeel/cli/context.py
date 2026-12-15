# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Show the same version-bound facts as the local read-only gateway."""

from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING

from rich.console import Console

from datakeel.storage.database import Database
from datakeel.versioning import require_current

if TYPE_CHECKING:
    import argparse

    from datakeel.cli.parsers import CommandGroup
    from datakeel.mcp.context_models import DatasetContext, ReviewFacts

_PROTECTED_CONFIG = "DATAKEEL_MCP_PROTECTED_CONFIG"
_GRADE_ZH = {"excellent": "优秀", "good": "良好", "fair": "一般", "poor": "较差"}
_MODALITY_ZH = {
    "image": "图像",
    "audio": "音频",
    "video": "视频",
    "text": "文本",
    "pointcloud": "点云",
    "tabular": "表格数据",
    "table": "表格",
    "document": "文档",
    "unknown": "未知",
    "other": "其他",
}
_REVIEW = {
    "no_batch": ("no batch", "暂无质检批次"),
    "not_inspected": ("not inspected", "尚未抽检"),
    "accepted": ("accepted", "抽检通过"),
    "rejected": ("rejected", "抽检未通过"),
    "ambiguous": ("ambiguous", "质检记录不明确"),
}
_DOCUMENTATION = {
    "missing": ("missing", "缺失"),
    "draft": ("draft", "草稿"),
    "published": ("published", "已发布"),
}
_GAPS = {
    "no_version": ("no version", "暂无版本"),
    "no_files": ("no files", "暂无文件"),
    "missing_hashes": ("missing hashes", "缺少文件哈希"),
    "missing_datasheet": ("missing datasheet", "缺少数据说明书"),
    "unpublished_datasheet": ("unpublished datasheet", "数据说明书未发布"),
    "no_annotation_batch": ("no annotation batch", "暂无标注质检批次"),
    "inspection_missing": ("missing inspection", "缺少抽检记录"),
    "inspection_rejected": ("inspection rejected", "抽检未通过"),
    "ambiguous_review": ("ambiguous review", "质检记录不明确"),
    "unassessed_findings": ("unassessed findings", "存在未评估的疑点"),
}


def register_parser(commands: CommandGroup) -> None:
    """Register the local context reader without loading MCP server dependencies."""
    command = commands.add_parser("context")
    command.description = "Read version, quality and review evidence for one local dataset."
    command.add_argument("dataset_id", metavar="DATASET_ID")
    command.add_argument("--json", action="store_true", help="Write the full JSON document")
    command.add_argument("--lang", choices=("en", "zh"), default="en", help="Summary language")


def _token(value: str | None) -> str:
    """Keep terminal output limited to identifiers, counts and fixed labels."""
    return value if value and re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", value) else "-"


def _review_lines(review: ReviewFacts, *, zh: bool) -> list[str]:
    status = _REVIEW[review.status][int(zh)]
    facts = [f"质检  {status}" if zh else f"Review  {status}"]
    if (suspected := review.suspected_findings) is not None:
        facts.append(f"疑点 {suspected}" if zh else f"suspected {suspected}")
    if (inspected := review.inspected) is not None:
        facts.append(f"抽检 {inspected}" if zh else f"inspected {inspected}")
    if (defective := review.defective) is not None:
        facts.append(f"不合格 {defective}" if zh else f"defective {defective}")
    lines = ["  ".join(facts)]
    if review.batch_id:
        batch = _token(review.batch_id)
        lines.append(f"质检批次  {batch}" if zh else f"Batch  {batch}")
    if review.inspection_id:
        inspection = _token(review.inspection_id)
        lines.append(f"抽检记录  {inspection}" if zh else f"Inspection  {inspection}")
    if change := review.rework:
        lines.append(
            f"返工  已修正 {change.corrected}  新增 {change.introduced}  "
            f"仍存在 {change.remaining}  未评估 {change.unassessed}"
            if zh
            else f"Rework  corrected {change.corrected}  introduced {change.introduced}  "
            f"remaining {change.remaining}  unassessed {change.unassessed}"
        )
    return lines


def _summary(data: DatasetContext, *, zh: bool) -> str:
    dataset = _token(data.dataset_id)
    version = _token(data.version_id)
    doc = _DOCUMENTATION[data.documentation.status][int(zh)]
    quality = data.quality
    score = "未评分" if zh else "not scored"
    if quality.score is not None:
        grade = _GRADE_ZH.get(quality.grade or "", "-") if zh else _token(quality.grade)
        score = f"{quality.score:g}/100  {grade}"
    if quality.database_rule_score is not None:
        label = "数据表规则" if zh else "database rules"
        score += f"  {label} {quality.database_rule_score:g}/100"
    labels = (_GAPS[gap][int(zh)] if gap in _GAPS else _token(gap) for gap in data.gaps)
    gaps = ("、" if zh else ", ").join(labels) or ("未发现" if zh else "none found")
    reads = ", ".join(map(_token, data.next_reads)) or "-"
    modalities = (
        "  ".join(
            f"{_MODALITY_ZH.get(key, _token(key)) if zh else _token(key)} {count}"
            for key, count in data.modalities.items()
        )
        or "-"
    )
    return "\n".join(
        [
            f"数据集  {dataset}" if zh else f"Dataset  {dataset}",
            f"版本 {version}  文件 {data.file_count}"
            if zh
            else f"Version  {version}  files {data.file_count}",
            f"模态  {modalities}" if zh else f"Modalities  {modalities}",
            f"质量  {score}  问题 {quality.issue_count}  严重 {quality.critical_count}"
            if zh
            else f"Quality  {score}  issues {quality.issue_count}  "
            f"critical {quality.critical_count}",
            f"文件  不完整 {quality.incomplete_files}  缺失哈希 {quality.missing_hashes}  "
            f"重复哈希 {quality.repeated_hashes}"
            if zh
            else f"Files  incomplete {quality.incomplete_files}  "
            f"missing hashes {quality.missing_hashes}  repeated hashes {quality.repeated_hashes}",
            *_review_lines(data.review, zh=zh),
            f"数据说明书  {doc}  交付资格未评估"
            if zh
            else f"Datasheet  {doc}  Delivery not evaluated",
            f"证据缺口  {gaps}" if zh else f"Evidence gaps  {gaps}",
            f"建议查询  {reads}" if zh else f"Next reads  {reads}",
        ]
    )


def dispatch(args: argparse.Namespace) -> None:
    """Read through the audited local policy without starting a server or migrating."""
    if _PROTECTED_CONFIG in os.environ:
        message = f"Local context is unavailable when {_PROTECTED_CONFIG} is set"
        raise ValueError(message)

    from datakeel.mcp.dataset_context import dataset_context  # noqa: PLC0415
    from datakeel.mcp.options import GatewayOptions  # noqa: PLC0415

    options = GatewayOptions(profile="readonly", dataset_id=args.dataset_id)
    db = Database()
    try:
        if db.sqlite:
            require_current(db)
        data = dataset_context(db, args.dataset_id, options)
    finally:
        db.engine.dispose()
    output = data.model_dump_json() if args.json else _summary(data, zh=args.lang == "zh")
    Console().file.write(output + "\n")
