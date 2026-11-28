# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Audit overlap in explicitly named local files and stream the evidence to disk."""

import argparse
from pathlib import Path

from rich.console import Console

from datakeel.cli.parsers import CommandGroup
from datakeel.core.llm_data_models import TrainingSource
from datakeel.core.subdocument_models import SubdocumentRequest
from datakeel.llm_data.subdocument import analyze_subdocuments

_LIMITS = {
    "min_unit_chars": "Minimum eligible unit length in characters",
    "max_unit_chars": "Maximum eligible unit length in characters",
    "max_line_bytes": "Maximum physical JSONL line size in bytes",
    "scratch_cache_kib": "SQLite page cache budget in KiB",
    "max_scratch_bytes": "Disposable SQLite index size limit in bytes",
    "witness_limit": "Maximum witnesses sampled per reported group",
    "group_sample_limit": "Maximum groups sampled in the summary",
}


def register_parser(commands: CommandGroup) -> None:
    """Register explicit source selectors and local output before database dispatch."""
    parser = commands.add_parser("training-subdocument-audit")
    parser.description = (
        "Write a JSON coverage report to stdout. Incomplete scans exit with code 2."
    )
    parser.add_argument(
        "--source",
        nargs=2,
        metavar=("ID", "PATH"),
        action="append",
        required=True,
        help="Select a local JSONL file under a stable source ID (repeatable)",
    )
    parser.add_argument(
        "--ledger",
        type=Path,
        required=True,
        help="Publish JSONL in an existing directory, replacing any previous ledger on completion",
    )
    parser.add_argument("--profile", choices=("strict-v1",), default="strict-v1")
    for name, help_text in _LIMITS.items():
        parser.add_argument(
            "--" + name.replace("_", "-"), type=int, default=argparse.SUPPRESS, help=help_text
        )


def dispatch(args: argparse.Namespace) -> None:
    """Emit the JSON report and return a nonzero exit status when coverage is incomplete."""
    sources = tuple(
        TrainingSource(file_id=file_id, path=path, filename=Path(path).name)
        for file_id, path in args.source
    )
    options = {name: getattr(args, name) for name in _LIMITS if hasattr(args, name)}
    try:
        request = SubdocumentRequest.model_validate({"profile": args.profile, **options})
        report = analyze_subdocuments(sources, request, args.ledger)
    except (ValueError, OSError) as error:
        Console(stderr=True, markup=False, highlight=False, emoji=False).print(str(error))
        raise SystemExit(2) from error
    Console(markup=False, highlight=False, emoji=False, soft_wrap=True).print(
        report.model_dump_json()
    )
    if not report.complete:
        raise SystemExit(2)
