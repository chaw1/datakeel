# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Validate declarative extensions without opening or initializing a database."""

import argparse
from pathlib import Path

from rich.console import Console

from datakeel.cli.parsers import CommandGroup
from datakeel.workflows.contracts import validate_all_contracts


def register_parser(commands: CommandGroup) -> None:
    """Register offline YAML validation options under the agent command group."""
    parser = commands.add_parser("validate")
    parser.add_argument("--path", type=Path)
    parser.add_argument("--kind", choices=("auto", "agent", "workflow"), default="auto")
    parser.add_argument("--json", action="store_true", dest="json_output")


def dispatch(args: argparse.Namespace) -> None:
    """Print the complete JSON report or concise located diagnostics and set exit status."""
    report = validate_all_contracts(target_path=args.path, kind=args.kind)
    console = Console(markup=False, highlight=False, soft_wrap=True)
    if args.json_output:
        console.print(report.model_dump_json(indent=2))
    else:
        failed = sum(not item.valid for item in report.items)
        console.print(
            f"Checked {len(report.items)} contracts: "
            f"{len(report.items) - failed} valid, {failed} invalid."
        )
        for item in report.items:
            for error in item.errors:
                console.print(error)
    if not report.valid:
        raise SystemExit(1)
