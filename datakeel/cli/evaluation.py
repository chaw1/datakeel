# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Readable and machine-readable Golden runs and saved model comparisons."""

import argparse
from pathlib import Path
from typing import Literal

from rich.console import Console

from datakeel.cli.parsers import CommandGroup
from datakeel.core.harness_eval import EvalReport
from datakeel.core.models import BoundaryModel
from datakeel.storage.database import Database


class EvaluationOptions(BoundaryModel):
    """Keep optional slice, model and output boundaries frozen and explicit."""

    case_ids: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    model: str | None = None
    compare: tuple[str, str] | None = None
    markdown: Path | None = None


def register_parser(commands: CommandGroup) -> None:
    """Register the Golden command independently of the root dispatch module."""
    sub = commands.add_parser("eval")
    sub.add_argument("--provider", choices=["fake", "openai", "anthropic"], default="fake")
    sub.add_argument("--golden-dir", type=Path)
    sub.add_argument("--json", action="store_true", dest="json_output")
    sub.add_argument("--case", action="append", default=[], dest="case_ids")
    sub.add_argument("--tag", action="append", default=[], dest="tags")
    sub.add_argument("--model")
    sub.add_argument("--compare", nargs=2, metavar=("EVAL_A", "EVAL_B"))
    sub.add_argument("--markdown", type=Path)


def dispatch(db: Database, args: argparse.Namespace) -> None:
    """Translate CLI switches into a typed evaluation request."""
    if args.compare and (args.case_ids or args.tags or args.model or args.golden_dir):
        msg = "--compare reads saved runs and cannot be combined with run filters or overrides"
        raise SystemExit(msg)
    evaluate(
        db,
        args.provider,
        args.golden_dir,
        json_output=args.json_output,
        options=EvaluationOptions(
            case_ids=tuple(args.case_ids),
            tags=tuple(args.tags),
            model=args.model,
            compare=args.compare,
            markdown=args.markdown,
        ),
    )


def _show(report: EvalReport, console: Console) -> None:
    console.print(
        f"Golden: {report.passed}/{report.total}; provider={report.provider}; model={report.model}"
    )
    console.print(f"Tokens: {report.total_tokens}; cost USD: {report.total_cost_usd}")
    if report.previous_id:
        console.print(
            f"Previous: {report.previous_id}; passed delta={report.passed_delta}; "
            f"token delta={report.token_delta}; cost delta={report.cost_delta}"
        )
    else:
        console.print("Previous: none (first run)")
    for case in report.cases:
        if not case.passed:
            console.print(f"FAIL {case.id}: {'; '.join(case.failures)}", markup=False)


def evaluate(
    db: Database,
    provider: Literal["fake", "openai", "anthropic"] = "fake",
    golden_dir: Path | None = None,
    *,
    json_output: bool = False,
    options: EvaluationOptions | None = None,
) -> None:
    """Run isolated conversations or compare two saved reports without invoking a model."""
    from datakeel.harness.evaluation import run_evaluation  # noqa: PLC0415
    from datakeel.harness.evaluation_markdown import evaluation_markdown  # noqa: PLC0415
    from datakeel.storage.harness_evaluations import get_evaluation  # noqa: PLC0415
    from datakeel.storage.harness_ops import diff_evaluations  # noqa: PLC0415

    request = options or EvaluationOptions()
    console = Console(markup=False, highlight=False, soft_wrap=True)
    if request.compare:
        previous, report = (get_evaluation(db, key) for key in request.compare)
    else:
        report = run_evaluation(
            db,
            provider,
            golden_dir,
            case_ids=request.case_ids,
            tags=request.tags,
            model=request.model,
        )
        previous = get_evaluation(db, report.previous_id) if report.previous_id else None
    markdown = evaluation_markdown(report, previous)
    if request.markdown:
        request.markdown.write_text(markdown, encoding="utf-8")
    if json_output:
        output = diff_evaluations(report, previous) if request.compare else report
        console.print(output.model_dump_json(indent=2))
    elif request.compare:
        console.print(markdown)
    else:
        _show(report, console)
    failed = (
        bool(diff_evaluations(report, previous).regressed)
        if request.compare
        else report.passed != report.total
    )
    if failed:
        raise SystemExit(1)
