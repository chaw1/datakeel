# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Offline-first planner benchmark command with machine and Markdown reports."""

import argparse
import math
from pathlib import Path

from rich.console import Console

from datakeel.cli.parsers import CommandGroup
from datakeel.harness.evaluation_markdown import cell
from datakeel.harness.intent_models import IntentEvalReport, IntentEvaluationRequest


def _pass_rate(value: str) -> float:
    result = float(value)
    if not math.isfinite(result) or not 0 <= result <= 1:
        msg = "Pass rate must be between 0 and 1"
        raise argparse.ArgumentTypeError(msg)
    return result


def register_parser(commands: CommandGroup) -> None:
    """Expose deterministic replay and explicit live-provider selection."""
    sub = commands.add_parser("eval-intents")
    sub.add_argument("--provider", choices=("fake", "openai", "anthropic"), default="fake")
    sub.add_argument("--model")
    sub.add_argument("--cases", type=Path)
    sub.add_argument("--case", dest="case_ids", action="append", default=[])
    sub.add_argument("--tag", dest="tags", action="append", default=[])
    sub.add_argument("--json", action="store_true", dest="json_output")
    sub.add_argument("--markdown", type=Path)
    sub.add_argument("--min-pass-rate", type=_pass_rate, default=1.0)


def intent_markdown(report: IntentEvalReport) -> str:
    """Make every metric denominator and failing turn visible in a portable report."""
    lines = [
        "# Intent planner evaluation",
        "",
        f"Provider: {cell(report.provider)}; model: {cell(report.model)}",
        f"Suite digest: {report.suite_digest}",
        f"Cases passed: {report.passed}/{report.total} ({report.pass_rate:.1%})",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
    ]
    lines.extend(
        f"| {cell(key)} | {cell(value if value is not None else 'n/a')} |"
        for key, value in report.metrics.model_dump().items()
    )
    lines.extend(
        [
            "",
            "| Case | Turn | Expected | Actual | Pass | Failures |",
            "| --- | ---: | --- | --- | --- | --- |",
        ]
    )
    for case in report.cases:
        for index, turn in enumerate(case.turns, start=1):
            row = (
                case.id,
                index,
                turn.expected_kind,
                turn.actual_kind,
                turn.passed,
                "; ".join(turn.failures),
            )
            lines.append("| " + " | ".join(cell(value) for value in row) + " |")
    return "\n".join(lines) + "\n"


def dispatch(args: argparse.Namespace) -> None:
    """Run without opening or migrating the user's authoritative database."""
    from datakeel.harness.intent_evaluation import run_intent_evaluation  # noqa: PLC0415

    report = run_intent_evaluation(
        IntentEvaluationRequest(
            provider=args.provider,
            model=args.model,
            cases=args.cases,
            tags=tuple(args.tags),
            case_ids=tuple(args.case_ids),
        )
    )
    markdown = intent_markdown(report)
    if args.markdown:
        args.markdown.write_text(markdown, encoding="utf-8")
    console = Console(markup=False, highlight=False, soft_wrap=True)
    console.print(report.model_dump_json(indent=2) if args.json_output else markdown)
    if report.pass_rate < args.min_pass_rate:
        raise SystemExit(1)
