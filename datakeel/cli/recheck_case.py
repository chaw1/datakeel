# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Replay one resubmission against an earlier revision and keep the result as a case folder.

The command adds no audit of its own: both sides go through the same leakage-only audit and
baseline comparison as ``audit --leakage-only --baseline``. It only fixes the inputs as receipt
bytes, records their digests and labels, and renders who may see which file.
"""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from rich.console import Console

from datakeel import __version__
from datakeel.cli.audit import AUDIT_ERRORS, receipt_json, run_audit
from datakeel.cli.parsers import CommandGroup
from datakeel.cli.recheck_case_report import (
    AFTER_RECEIPT,
    BEFORE_RECEIPT,
    CASE_FILE,
    CHECKLIST_FILE,
    NOTE_FILE,
    return_note,
    review_checklist,
    terminal_summary,
)
from datakeel.core.errors import ValidationError
from datakeel.delivery.audit_models import AuditRequest, AuditResult
from datakeel.delivery.recheck_case import (
    CaseRecord,
    CaseTool,
    RevisionSource,
    build_case,
    case_revision,
    dataset_label,
    installed_from,
    revision_label,
)

if TYPE_CHECKING:
    from datakeel.cli.recheck_case_text import Lang

FORMATS = (
    "auto",
    "images",
    "coco",
    "yolo",
    "jsonl",
    "csv",
    "parquet",
    "fiftyone",
    "hf-imagefolder",
)


def register_parser(commands: CommandGroup) -> None:
    """Register the offline resubmission review before settings or storage initialization."""
    command = commands.add_parser("recheck-case")
    command.description = (
        "Compare a resubmitted dataset with an earlier revision or receipt and write a return "
        "note for the supplier plus an internal review checklist."
    )
    command.add_argument("after", metavar="AFTER", help="the resubmitted dataset (file or folder)")
    earlier = command.add_mutually_exclusive_group(required=True)
    earlier.add_argument("--before", type=Path, metavar="PATH", help="the earlier revision")
    earlier.add_argument(
        "--baseline",
        type=Path,
        metavar="RECEIPT",
        help="an earlier audit --json receipt instead of the earlier data",
    )
    command.add_argument(
        "--out",
        type=Path,
        required=True,
        metavar="DIR",
        help="a new or empty folder for the case files; never overwritten",
    )
    command.add_argument("--before-label", metavar="NAME", help="name of the earlier revision")
    command.add_argument("--after-label", metavar="NAME", help="name of the resubmission")
    command.add_argument(
        "--dataset", metavar="NAME", help="dataset both revisions belong to; merges summaries"
    )
    command.add_argument("--format", choices=FORMATS, default="auto")
    command.add_argument(
        "--lang", choices=("en", "zh"), default="en", help="language of the written notes"
    )


def _check_out(out: Path, targets: tuple[Path, ...]) -> None:
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        message = "--out must be a new or empty directory; an earlier case is never overwritten"
        raise ValidationError(message)
    folder = out.resolve()
    for target in targets:
        root = target.resolve()
        if root.is_dir() and folder.is_relative_to(root):
            message = "--out must be outside the dataset directories"
            raise ValidationError(message)


def _before_receipt(args: argparse.Namespace) -> tuple[RevisionSource, bytes]:
    if args.baseline is None:
        request = AuditRequest(path=args.before, format=args.format, leakage_only=True)
        return "dataset", (receipt_json(run_audit(request)) + "\n").encode()
    try:
        return "receipt", args.baseline.read_bytes()
    except OSError as error:
        message = f"Baseline receipt could not be read ({type(error).__name__})"
        raise ValidationError(message) from error


def _after_result(args: argparse.Namespace, before: bytes) -> AuditResult:
    # The engine compares exactly the bytes that are hashed and kept in the case folder.
    with TemporaryDirectory(prefix="datakeel-recheck-") as temporary:
        baseline = Path(temporary) / BEFORE_RECEIPT
        baseline.write_bytes(before)
        request = AuditRequest(
            path=args.after, format=args.format, leakage_only=True, baseline=baseline
        )
        return run_audit(request)


def _case_files(args: argparse.Namespace) -> tuple[CaseRecord, dict[str, bytes]]:
    labels = revision_label(args.before_label), revision_label(args.after_label)
    dataset = dataset_label(args.dataset)
    targets = tuple(Path(path) for path in (args.before, args.after) if path is not None)
    _check_out(args.out, targets)
    source, before = _before_receipt(args)
    result = _after_result(args, before)
    if result.recheck is None:
        message = "The audit returned no comparison with the earlier receipt"
        raise ValidationError(message)
    after = (receipt_json(result) + "\n").encode()
    case = build_case(
        CaseTool(version=__version__, installed_from=installed_from(), format_option=args.format),
        case_revision(labels[0], source, BEFORE_RECEIPT, before),
        case_revision(labels[1], "dataset", AFTER_RECEIPT, after),
        result.recheck,
        dataset,
    )
    lang: Lang = args.lang
    files = {
        BEFORE_RECEIPT: before,
        AFTER_RECEIPT: after,
        CASE_FILE: (case.model_dump_json(indent=2) + "\n").encode(),
        CHECKLIST_FILE: review_checklist(case, result.recheck, lang).encode(),
        NOTE_FILE: return_note(case, result.recheck, lang).encode(),
    }
    return case, files


def _write(out: Path, files: dict[str, bytes]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        with (out / name).open("xb") as stream:
            stream.write(data)


def dispatch(args: argparse.Namespace) -> None:
    """Exit 0 with a comparable case, 1 when no conclusion can be drawn, 2 on input errors."""
    try:
        case, files = _case_files(args)
        _write(args.out, files)
    except AUDIT_ERRORS as error:
        Console(stderr=True).print(
            f"Recheck case failed: {error}", markup=False, highlight=False, soft_wrap=True
        )
        raise SystemExit(2) from error
    Console().print(
        terminal_summary(case, str(args.out), args.lang),
        markup=False,
        highlight=False,
        soft_wrap=True,
    )
    if not case.comparable:
        raise SystemExit(1)
