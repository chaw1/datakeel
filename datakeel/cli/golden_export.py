# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Register and dispatch authorized real-session to Golden draft exports."""

import argparse
from pathlib import Path

from rich.console import Console

from datakeel.cli.parsers import CommandGroup
from datakeel.storage.database import Database


def register_parser(commands: CommandGroup) -> None:
    """Add the explicit file-writing command to the Agent group."""
    sub = commands.add_parser("export-golden")
    sub.add_argument("conversation_id")
    sub.add_argument("--output", type=Path, required=True)
    sub.add_argument("--case-id", default="session-draft")
    sub.add_argument("--tags", nargs="+", default=[])
    sub.add_argument("--actor", default="local")


def dispatch(db: Database, args: argparse.Namespace) -> None:
    """Export without invoking a model or mutating conversation history."""
    from datakeel.harness.export_golden import (  # noqa: PLC0415
        GoldenExportRequest,
        export_golden,
    )

    draft = export_golden(
        db,
        GoldenExportRequest(
            conversation_id=args.conversation_id,
            output=args.output,
            case_id=args.case_id,
            tags=tuple(args.tags),
            actor=args.actor,
        ),
    )
    Console(markup=False).print(
        f"Golden draft: {draft.id}; {len(draft.turns)} turns. Review draft_notes before promotion."
    )
