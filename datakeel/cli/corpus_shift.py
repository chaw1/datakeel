# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Compare two explicit local corpus manifests before any business database setup."""

import argparse
import sqlite3
from pathlib import Path

from pydantic import ValidationError
from rich.console import Console

from datakeel.cli.parsers import CommandGroup
from datakeel.core.corpus_shift import ShiftConfig
from datakeel.llm_data.shift_audit import analyze_shift


def register_parser(commands: CommandGroup) -> None:
    """Register the offline auditor and its hard resource limits."""
    parser = commands.add_parser("corpus-shift")
    parser.description = "Compare two local corpus snapshots"
    parser.add_argument("--reference", type=Path, required=True, help="Frozen reference manifest")
    parser.add_argument("--candidate", type=Path, required=True, help="Candidate manifest")
    parser.add_argument("--json", action="store_true", help="Emit the full versioned JSON report")
    parser.add_argument(
        "--min-documents",
        type=int,
        default=argparse.SUPPRESS,
        help="Minimum documents and clusters per side",
    )
    parser.add_argument(
        "--max-scratch-bytes",
        type=int,
        default=argparse.SUPPRESS,
        help="Hard byte limit for the disposable SQLite database",
    )
    parser.add_argument(
        "--witness-limit",
        type=int,
        default=argparse.SUPPRESS,
        help="Maximum public review references overall",
    )


def dispatch(args: argparse.Namespace) -> None:
    """Publish only after both scans, integrity checks and report construction succeed."""
    errors = Console(stderr=True, markup=False, highlight=False, emoji=False, soft_wrap=True)
    try:
        config = ShiftConfig.model_validate(
            {name: getattr(args, name) for name in ShiftConfig.model_fields if hasattr(args, name)}
        )
        report = analyze_shift(args.reference, args.candidate, config)
    except ValidationError:
        errors.print("Invalid audit limits or schema")
        raise SystemExit(2) from None
    except (OSError, sqlite3.Error, RecursionError):
        errors.print("Unable to read local inputs or complete the temporary SQLite scan")
        raise SystemExit(2) from None
    except ValueError as error:
        errors.print(str(error))
        raise SystemExit(2) from None
    console = Console(markup=False, highlight=False, emoji=False, soft_wrap=True)
    if args.json:
        console.print(report.model_dump_json())
        return
    comparison = report.global_comparison
    console.print(
        f"Distinct document IDs: {comparison.reference_documents} → "
        f"{comparison.candidate_documents}"
    )
    console.print(f"Global JSD (bits): {comparison.by_document.jsd}")
    console.print(f"Reference mass retained: {comparison.by_document.reference_retained_mass}")
    console.print(f"Comparison flags: {', '.join(comparison.flags) or 'none'}")
    console.print("Use --json for category counts, strata, receipts and review references.")
