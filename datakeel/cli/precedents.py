# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Inspect reviewed precedents using the same local read boundary as the MCP gateway."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, get_args

from rich.console import Console

from datakeel.core.annotation_models import FindingCode
from datakeel.core.annotation_precedents import AnnotationPrecedents, AnnotationPrecedentsParams
from datakeel.core.errors import ValidationError
from datakeel.core.models import JsonDocument
from datakeel.core.production_precedents import ProductionPrecedents, ProductionPrecedentsParams
from datakeel.ontology.precedent_text import annotation_text, production_text
from datakeel.ontology.tool_models import ToolCallContext
from datakeel.ontology.tooling import invoke_tool
from datakeel.storage.database import Database
from datakeel.versioning import require_current

if TYPE_CHECKING:
    import argparse

    from datakeel.cli.parsers import CommandGroup


def register_parser(commands: CommandGroup) -> None:
    """Keep the two sources explicit so a task ID cannot be interpreted as a dataset ID."""
    parser = commands.add_parser("precedents")
    parser.description = "Look up historical review examples for a new annotation task."
    sources = parser.add_subparsers(dest="source", required=True)
    qa = sources.add_parser("annotation", help="Match current findings to prior rework")
    qa.add_argument("dataset_id", metavar="DATASET_ID")
    qa.add_argument("--version-id", help="Pin the version. Defaults to the current scored version.")
    qa.add_argument("--code", choices=get_args(FindingCode))
    production = sources.add_parser("production", help="Compare independently reviewed drafts")
    production.add_argument("project_id", metavar="PROJECT_ID")
    production.add_argument("task_id", metavar="TASK_ID")
    for command in (qa, production):
        command.add_argument("--limit", type=int, choices=range(1, 6), default=3)
        command.add_argument("--json", action="store_true")
        command.add_argument("--lang", choices=("en", "zh"), default="en")


def dispatch(args: argparse.Namespace) -> None:
    """Run an audited query against an existing local store only."""
    if "DATAKEEL_MCP_PROTECTED_CONFIG" in os.environ:
        message = "Local precedents are unavailable with DATAKEEL_MCP_PROTECTED_CONFIG"
        raise ValueError(message)
    annotation = args.source == "annotation"
    params = (
        AnnotationPrecedentsParams(
            dataset_id=args.dataset_id, version_id=args.version_id, code=args.code, limit=args.limit
        )
        if annotation
        else ProductionPrecedentsParams(
            project_id=args.project_id, task_id=args.task_id, limit=args.limit
        )
    )
    db = Database()
    try:
        if db.sqlite:
            require_current(db)
        result = invoke_tool(
            db,
            "annotation_precedents" if annotation else "production_precedents",
            JsonDocument(params.model_dump(mode="json", exclude_none=True)),
            ToolCallContext(),
            entry="mcp",
        )
    finally:
        db.engine.dispose()
    if result.status != "SUCCEEDED":
        raise ValidationError(result.error or "Precedent read failed")
    raw = result.content.root["data"]
    zh = args.lang == "zh"
    if annotation:
        qa = AnnotationPrecedents.model_validate(raw)
        text = qa.model_dump_json() if args.json else annotation_text(qa, zh=zh)
    else:
        production = ProductionPrecedents.model_validate(raw)
        text = production.model_dump_json() if args.json else production_text(production, zh=zh)
    Console().file.write(text + "\n")
