# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""One-command local dataset inspection with deterministic output and CI exit statuses."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

import yaml
from pydantic import ValidationError as ModelValidationError
from rich.console import Console

from datakeel.cli import episode_audit
from datakeel.cli.audit_recheck_report import recheck_lines
from datakeel.cli.parsers import CommandGroup
from datakeel.core.errors import DatakeelError
from datakeel.delivery.audit import audit_dataset
from datakeel.delivery.audit_models import AuditRequest, AuditResult, ParquetAuditOptions
from datakeel.delivery.audit_paths import open_source
from datakeel.persistence import Database
from datakeel.persistence.canonical import canonical_schema
from datakeel.persistence.legacy import schema_contributions
from datakeel.quality.models import IssueView, QualityView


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
        "--baseline",
        type=Path,
        metavar="RECEIPT",
        help="compare findings by content with an earlier audit --json receipt",
    )
    command.add_argument(
        "--fail-on-new",
        action="store_true",
        help="with --baseline, exit 1 on new findings or when receipts are not comparable",
    )
    command.add_argument(
        "--leakage-only",
        action="store_true",
        help="check cross-split leakage only and skip image quality scoring",
    )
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


_PAIR_LIMIT = 20
_TITLE = "# Dataset audit"
_EXAMPLES = 3
_SEVERITY_ORDER = {"critical": 0, "error": 1, "warning": 2, "info": 3}
_MORE = "in the JSON report (`--json`)"
# Expected input failures that end an offline audit with exit status 2.
AUDIT_ERRORS = (DatakeelError, ModelValidationError, OSError, ValueError, yaml.YAMLError)


def _leakage_lines(result: AuditResult) -> list[str]:
    pairs = result.leakage.pairs
    if not pairs:
        return []
    kinds = Counter(pair.kind for pair in pairs)
    lines = [
        "",
        f"## Cross-split leakage ({len(pairs)})",
        "",
        "Signals: " + ", ".join(f"{kind}={count}" for kind, count in sorted(kinds.items())),
        "",
    ]
    lines.extend(
        f"- [{pair.kind}] {pair.left_id} ({pair.left_split}) ↔ "
        f"{pair.right_id} ({pair.right_split}); distance={pair.distance}"
        for pair in pairs[:_PAIR_LIMIT]
    )
    if len(pairs) > _PAIR_LIMIT:
        lines.append(f"- ... {len(pairs) - _PAIR_LIMIT} more pairs {_MORE}")
    return lines


def _issue_lines(quality: QualityView) -> list[str]:
    groups: dict[tuple[str, str], list[IssueView]] = defaultdict(list)
    for issue in quality.issues:
        groups[issue.code or "unspecified", issue.severity].append(issue)
    if not groups:
        return []
    ordered = sorted(
        groups.items(),
        key=lambda item: (_SEVERITY_ORDER.get(item[0][1], len(_SEVERITY_ORDER)), -len(item[1])),
    )
    lines = [
        "",
        f"## Issues by code ({len(quality.issues)})",
        "",
        "| Code | Severity | Count |",
        "| --- | --- | ---: |",
        *(f"| `{code}` | {severity} | {len(items)} |" for (code, severity), items in ordered),
    ]
    for (code, severity), items in ordered:
        lines.extend(["", f"### `{code}` ({severity}, {len(items)})", ""])
        lines.extend(f"- {item.message}" for item in items[:_EXAMPLES])
        if len(items) > _EXAMPLES:
            lines.append(f"- ... {len(items) - _EXAMPLES} more {_MORE}")
    return lines


def markdown_report(result: AuditResult) -> str:
    """Render concise, stable Markdown grouped by finding, without exposing source content.

    Leakage pairs and quality issues are bounded per group; the JSON report keeps every entry.
    With a baseline, the comparison follows the gate line, and a not-comparable recheck is
    never shown as a plain pass.
    """
    quality = result.quality
    split_text = ", ".join(f"{name}={count}" for name, count in result.splits.items()) or "none"
    samples = sum(result.splits.values()) + result.unassigned_count
    lines = [
        _TITLE,
        "",
        f"Format: {result.format} · Samples: {samples}",
        f"Quality: {quality.total:.2f}/100 ({quality.grade})"
        if quality is not None
        else "Quality: not assessed (--leakage-only)",
        f"Splits: {split_text}; unassigned={result.unassigned_count}",
        f"Cross-split leakage: {len(result.leakage.pairs)} signals ({result.leakage_status})",
    ]
    if quality is not None:
        lines.extend(
            [
                "",
                "| Dimension | Score |",
                "| --- | ---: |",
                *(
                    f"| {name}{'' if value.included else ' (excluded)'} | {value.score:.2f} |"
                    for name, value in quality.dimensions.items()
                ),
            ]
        )
    gate = ", ".join(result.gate_failures)
    recheck = result.recheck
    if (
        recheck is not None
        and not recheck.comparable
        and "recheck_not_comparable" not in result.gate_failures
    ):
        warning = "recheck NOT COMPARABLE (not a pass; --fail-on-new blocks it)"
        gate = f"{gate} · {warning}" if gate else warning
    lines.extend(["", f"Gate: {gate or 'PASS'}"])
    if recheck is not None:
        lines.extend(recheck_lines(recheck, samples))
    lines.extend(_leakage_lines(result))
    if quality is not None:
        lines.extend(_issue_lines(quality))
    return "\n".join(lines) + "\n"


def _validate_profile(args: argparse.Namespace, parquet: ParquetAuditOptions | None) -> None:
    if args.format == "lerobot" and parquet is not None:
        message = "Parquet column and limit options require --format parquet"
        raise ValueError(message)
    if args.format == "lerobot" and args.leakage_only:
        message = "--leakage-only does not apply to --format lerobot, which has no quality score"
        raise ValueError(message)
    if args.format != "lerobot" and args.episode_sidecar is not None:
        message = "--episode-sidecar requires --format lerobot"
        raise ValueError(message)
    if args.format == "lerobot" and (args.baseline is not None or args.fail_on_new):
        message = "--baseline and --fail-on-new do not apply to --format lerobot yet"
        raise ValueError(message)
    if args.fail_on_new and args.baseline is None:
        message = "--fail-on-new needs an earlier receipt: add --baseline RECEIPT.json"
        raise ValueError(message)


def run_audit(request: AuditRequest) -> AuditResult:
    """Run one audit in a private temporary SQLite workspace that is removed afterwards."""
    with TemporaryDirectory(prefix="datakeel-audit-") as temporary:
        workspace = Path(temporary)
        db = Database(f"sqlite:///{workspace / 'audit.db'}")
        try:
            db.migrate(schema_contributions(), canonical=canonical_schema())
            samples = workspace / "samples"
            samples.mkdir()
            return audit_dataset(db, request, samples)
        finally:
            db.engine.dispose()


def receipt_json(result: AuditResult) -> str:
    """Serialize the receipt exactly as ``audit --json`` prints it, before the final newline."""
    return json.dumps(result.model_dump(mode="json"), sort_keys=True, ensure_ascii=False, indent=2)


def _write_report(destination: Path, request: AuditRequest, markdown: str) -> None:
    parent = destination.parent.resolve(strict=True)
    target = parent / destination.name
    if target.is_symlink() or (target.exists() and not target.is_file()):
        message = "--report must name a regular file, not a symlink or directory"
        raise ValueError(message)
    if target.exists():
        if any(path and target.samefile(path) for path in (request.path, request.baseline)):
            message = "--report would overwrite the dataset or baseline receipt"
            raise ValueError(message)
        root = request.path.resolve(strict=True)
        if root.is_file():
            root = root.parent
        if parent.is_relative_to(root):
            header = (_TITLE + "\n").encode()
            with open_source(parent, target.name) as stream:
                if stream.read(len(header)) != header:
                    message = "--report would overwrite a dataset file"
                    raise ValueError(message)
    # Replace the destination entry without writing through any link to the original data.
    with NamedTemporaryFile(dir=parent, delete=False) as staged:
        temporary = Path(staged.name)
        try:
            staged.write(markdown.encode("utf-8"))
            staged.flush()
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)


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
            leakage_only=args.leakage_only,
            parquet=parquet,
            baseline=args.baseline,
            fail_on_new=args.fail_on_new,
        )
        result = run_audit(request)
        report = markdown_report(result)
        if args.report is not None:
            _write_report(args.report, request, report)
    except AUDIT_ERRORS as error:
        payload = json.dumps(
            {"error": {"code": "audit_input_error", "message": str(error)}}, sort_keys=True
        )
        Console(stderr=not args.json_output, emoji=False).print(
            payload if args.json_output else f"Audit failed: {error}",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )
        raise SystemExit(2) from error
    output = receipt_json(result) if args.json_output else report
    Console(emoji=False).print(
        output,
        markup=False,
        highlight=False,
        soft_wrap=True,
        end="" if output.endswith("\n") else "\n",
    )
    if result.gate_failures:
        raise SystemExit(1)
