# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""One-command local dataset inspection with deterministic output and CI exit statuses."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml
from pydantic import ValidationError as ModelValidationError
from rich.console import Console

from datakeel.cli import episode_audit
from datakeel.cli.parsers import CommandGroup
from datakeel.core.errors import DatakeelError
from datakeel.delivery.audit import audit_dataset
from datakeel.delivery.audit_models import AuditRequest, AuditResult, ParquetAuditOptions
from datakeel.persistence import Database
from datakeel.persistence.canonical import canonical_schema
from datakeel.persistence.legacy import schema_contributions


def register_parser(commands: CommandGroup) -> None:
    """Register audit before application settings, routing and configured storage initialization."""
    command = commands.add_parser("audit")
    command.add_argument("path")
    command.add_argument(
        "--format",
        choices=[
            "auto",
            "images",
            "coco",
            "yolo",
            "jsonl",
            "csv",
            "parquet",
            "lerobot",
            "fiftyone",
            "hf-imagefolder",
        ],
        default="auto",
    )
    command.add_argument("--json", action="store_true", dest="json_output")
    command.add_argument("--report", type=Path)
    command.add_argument("--fail-under", type=float)
    command.add_argument("--fail-on-leakage", action="store_true")
    command.add_argument(
        "--episode-sidecar",
        metavar="PATH",
        help="use a root-relative, SHA-256-bound episode index with --format lerobot",
    )
    parquet = command.add_argument_group("local Parquet input (--format parquet)")
    for role in ("text", "path", "split", "label", "group"):
        parquet.add_argument(
            f"--{role}-column", metavar="NAME", help=f"use NAME as the {role} column"
        )
    parquet.add_argument("--max-records", type=int, help="total record limit (default 10,000)")
    parquet.add_argument(
        "--max-decoded-bytes", type=int, help="selected UTF-8 payload limit (default 64 MiB)"
    )


def _parquet_options(args: argparse.Namespace) -> ParquetAuditOptions | None:
    values = {
        name: value
        for name, value in vars(args).items()
        if name in ParquetAuditOptions.model_fields and value is not None
    }
    return ParquetAuditOptions.model_validate(values) if values else None


def markdown_report(result: AuditResult) -> str:
    """Render concise, stable Markdown from measured facts without exposing source content."""
    quality = result.quality
    split_text = ", ".join(f"{name}={count}" for name, count in result.splits.items()) or "none"
    lines = [
        "# Dataset audit",
        "",
        f"Format: {result.format} · Samples: {quality.file_count}",
        f"Quality: {quality.total:.2f}/100 ({quality.grade})",
        f"Splits: {split_text}; unassigned={result.unassigned_count}",
        f"Cross-split leakage: {len(result.leakage.pairs)} signals ({result.leakage_status})",
        "",
        "| Dimension | Score |",
        "| --- | ---: |",
        *(
            f"| {name}{'' if value.included else ' (excluded)'} | {value.score:.2f} |"
            for name, value in quality.dimensions.items()
        ),
        "",
        "Gate: " + (", ".join(result.gate_failures) if result.gate_failures else "PASS"),
    ]
    lines.extend(
        f"- [{pair.kind}] {pair.left_id} ({pair.left_split}) ↔ "
        f"{pair.right_id} ({pair.right_split}); distance={pair.distance}"
        for pair in result.leakage.pairs
    )
    lines.extend(f"- [{issue.severity}] {issue.message}" for issue in quality.issues)
    return "\n".join(lines) + "\n"


def _validate_profile(args: argparse.Namespace, parquet: ParquetAuditOptions | None) -> None:
    if args.format == "lerobot" and parquet is not None:
        message = "Parquet column and limit options require --format parquet"
        raise ValueError(message)
    if args.format != "lerobot" and args.episode_sidecar is not None:
        message = "--episode-sidecar requires --format lerobot"
        raise ValueError(message)


def dispatch(args: argparse.Namespace) -> None:
    """Exit 0 on completion, 1 on gate violation, or 2 on invalid/unreadable inputs."""
    try:
        parquet = _parquet_options(args)
        _validate_profile(args, parquet)
        if args.format == "lerobot":
            episode_audit.dispatch(args)
            return
        request = AuditRequest(
            path=args.path,
            format=args.format,
            fail_under=args.fail_under,
            fail_on_leakage=args.fail_on_leakage,
            parquet=parquet,
        )
        with TemporaryDirectory(prefix="datakeel-audit-") as temporary:
            workspace = Path(temporary)
            db = Database(f"sqlite:///{workspace / 'audit.db'}")
            try:
                db.migrate(schema_contributions(), canonical=canonical_schema())
                samples = workspace / "samples"
                samples.mkdir()
                result = audit_dataset(db, request, samples)
            finally:
                db.engine.dispose()
        report = markdown_report(result)
        if args.report is not None:
            args.report.write_text(report, encoding="utf-8")
    except (DatakeelError, ModelValidationError, OSError, ValueError, yaml.YAMLError) as error:
        payload = json.dumps(
            {"error": {"code": "audit_input_error", "message": str(error)}}, sort_keys=True
        )
        Console(stderr=not args.json_output).print(
            payload if args.json_output else f"Audit failed: {error}",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )
        raise SystemExit(2) from error
    output = (
        json.dumps(result.model_dump(mode="json"), sort_keys=True, ensure_ascii=False, indent=2)
        if args.json_output
        else report
    )
    Console().print(
        output,
        markup=False,
        highlight=False,
        soft_wrap=True,
        end="" if output.endswith("\n") else "\n",
    )
    if result.gate_failures:
        raise SystemExit(1)
