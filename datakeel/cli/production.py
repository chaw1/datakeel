# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Prepare, inspect, approve and execute production workflows from a local terminal."""

import argparse
from datetime import UTC, datetime
from pathlib import Path

from rich.console import Console

from datakeel.actions import service
from datakeel.actions.models import ActionContext, ApprovalDecision, ExecuteRequest
from datakeel.cli.parsers import CommandGroup
from datakeel.cli.production_regions import read_regions
from datakeel.core.data_asset_models import AccessContext
from datakeel.core.models import BoundaryModel, JsonDocument
from datakeel.ontology.functions import invoke_function
from datakeel.storage.database import Database
from datakeel.storage.production_reaper import reap_expired_leases
from datakeel.storage.workbench_reads import revision_candidates


def register_parser(commands: CommandGroup) -> None:
    """Expose explicit preparation and human decisions with no implicit approval."""
    group = commands.add_parser("production")
    subcommands = group.add_subparsers(dest="production_command", required=True)
    prepare = subcommands.add_parser("prepare")
    prepare.add_argument("action")
    prepare.add_argument("file", type=Path)
    prepare.add_argument("--actor", default="local")
    prepare.add_argument("--scopes", nargs="+", default=["*"])
    for command in ("approve", "reject", "execute", "plan"):
        sub = subcommands.add_parser(command)
        sub.add_argument("id")
        sub.add_argument("--actor", default="local")
        if command != "plan":
            sub.add_argument("--digest", required=True)
    read = subcommands.add_parser("read")
    read.add_argument("function")
    read.add_argument("file", type=Path)
    read.add_argument("--actor", default="local")
    export = subcommands.add_parser("candidates", help="Export a saved primary tile pool as JSON")
    export.add_argument("task_id")
    export.add_argument("revision_id")
    export.add_argument("--actor", default="local")
    regions = subcommands.add_parser(
        "regions", help="Encode original task regions for local review"
    )
    regions.add_argument("plan", type=Path)
    regions.add_argument("--actor", default="local")
    pack = subcommands.add_parser("review-pack", help="Write a local blind review form with crops")
    pack.add_argument("plan", type=Path)
    pack.add_argument("selection", type=Path)
    pack.add_argument("--output", type=Path, required=True)
    pack.add_argument("--actor", default="local")
    subcommands.add_parser("demo")
    reap = subcommands.add_parser("reap")
    reap.add_argument("--now", help="UTC ISO time to evaluate leases against; defaults to now")
    reap.add_argument("--limit", type=int, default=500)


def _utc(value: str) -> datetime:
    moment = datetime.fromisoformat(value)
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def _control(db: Database, args: argparse.Namespace) -> BoundaryModel:
    if args.production_command == "prepare":
        return service.prepare_action(
            db,
            args.action,
            JsonDocument.model_validate_json(args.file.read_text(encoding="utf-8")),
            ActionContext(actor=args.actor, scopes=args.scopes),
        )
    if args.production_command in {"approve", "reject"}:
        return service.approve_plan(
            db,
            args.id,
            ApprovalDecision(
                approve=args.production_command == "approve",
                plan_digest=args.digest,
                actor=args.actor,
            ),
        )
    if args.production_command == "plan":
        return service.get_plan(db, args.id)
    return service.execute_plan(
        db, args.id, ExecuteRequest(plan_digest=args.digest, actor=args.actor)
    )


def dispatch(db: Database, args: argparse.Namespace) -> None:
    """Print stable JSON plans, read functions and receipts for shell automation."""
    if args.production_command == "read":
        result = invoke_function(
            db,
            args.function,
            JsonDocument.model_validate_json(args.file.read_text(encoding="utf-8")),
            access=AccessContext(actor=args.actor, entry="ask", scope="query"),
        )
    elif args.production_command == "candidates":
        result, _, _ = revision_candidates(
            db,
            args.task_id,
            args.revision_id,
            AccessContext(actor=args.actor, entry="ask", scope="query"),
        )
    elif args.production_command == "regions":
        result = read_regions(db, args.plan, args.actor)
    elif args.production_command == "review-pack":
        from datakeel.cli.production_review import write_review_pack  # noqa: PLC0415

        result = write_review_pack(db, args.plan, args.selection, args.output, args.actor)
    elif args.production_command == "demo":
        from datakeel.cli.production_demo import seed_production_demo  # noqa: PLC0415

        result = seed_production_demo(db)
    elif args.production_command == "reap":
        result = reap_expired_leases(db, now=_utc(args.now) if args.now else None, limit=args.limit)
    else:
        result = _control(db, args)
    Console().file.write(result.model_dump_json() + "\n")
