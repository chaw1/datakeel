# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Golden slicing and model comparisons reuse persisted, measured case evidence."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import TYPE_CHECKING

import pytest
import yaml

from datakeel import cli
from datakeel.cli.evaluation import EvaluationOptions, dispatch, evaluate
from datakeel.core.agent_models import ScriptedResponse
from datakeel.core.errors import ValidationError
from datakeel.core.harness_eval import EvalReport, GoldenCase, GoldenExpect, GoldenTurn
from datakeel.core.models import new_id
from datakeel.harness.evaluation import run_evaluation
from datakeel.harness.evaluation_markdown import evaluation_markdown
from datakeel.harness.selection import select_cases
from datakeel.storage.harness_evaluations import get_evaluation, save_evaluation
from datakeel.storage.harness_ops import diff_evaluations

if TYPE_CHECKING:
    from pathlib import Path

    from datakeel.storage.database import Database


def _suite(directory: Path) -> list[GoldenCase]:
    cases = [
        GoldenCase(
            id=identifier,
            description="Generated selection fixture",
            tags=tags,
            turns=[
                GoldenTurn(input="hello", mode="agent", script=[ScriptedResponse(content="done")])
            ],
            expect=GoldenExpect(answer_contains=["done"]),
        )
        for identifier, tags in (
            ("a", ("smoke", "en")),
            ("b", ("smoke", "zh")),
            ("c", ("slow", "zh")),
        )
    ]
    for case in cases:
        (directory / f"{case.id}.yaml").write_text(yaml.safe_dump(case.model_dump(mode="json")))
    return cases


def test_repeated_ids_and_tags_union_within_filters_and_intersect_across_them(
    tmp_path: Path,
) -> None:
    """Selecting slices is stable, exact and typo-safe before model invocation."""
    cases = _suite(tmp_path)
    assert [case.id for case in select_cases(cases, ("c", "a", "a"))] == ["a", "c"]
    assert [case.id for case in select_cases(cases, tags=("smoke", "slow"))] == ["a", "b", "c"]
    assert [case.id for case in select_cases(cases, ("a", "c"), ("smoke",))] == ["a"]
    for ids, tags in ((("missing",), ()), ((), ("missing",)), (("a",), ("slow",))):
        with pytest.raises(ValidationError):
            select_cases(cases, ids, tags)


def test_targeted_golden_runs_persist_model_usage_latency_and_suite_digest(
    db: Database,
    tmp_path: Path,
) -> None:
    """Model overrides reach actual provider requests and survive report deserialization."""
    _suite(tmp_path)
    first = run_evaluation(db, golden_dir=tmp_path, case_ids=("a", "b"), tags=("en",))
    second = run_evaluation(db, golden_dir=tmp_path, case_ids=("a",), model="fake-demo")
    assert [case.id for case in first.cases] == ["a"]
    assert first.suite_digest == second.suite_digest
    assert second.model == "fake-demo"
    assert second.passed == second.total == 1
    assert second.total_tokens > 0
    assert second.total_latency_ms is not None
    assert second.total_latency_ms > 0
    assert get_evaluation(db, second.id) == second
    other = run_evaluation(db, golden_dir=tmp_path, case_ids=("b",))
    assert other.suite_digest != first.suite_digest


def test_cli_slices_and_writes_markdown_from_same_json_report(
    db: Database,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Repeatable public flags and Markdown work together on a selected subset."""
    _suite(tmp_path)
    markdown = tmp_path / "report.md"
    args = cli.parser().parse_args(
        [
            "eval",
            "--golden-dir",
            str(tmp_path),
            "--case",
            "a",
            "--case",
            "b",
            "--tag",
            "en",
            "--model",
            "fake-demo",
            "--json",
            "--markdown",
            str(markdown),
        ]
    )
    dispatch(db, args)
    report = json.loads(capsys.readouterr().out)
    assert report["total"] == 1
    assert report["model"] == "fake-demo"
    assert "Pass rate" in markdown.read_text()
    assert report["id"] in markdown.read_text()


def _comparison_reports(db: Database, tmp_path: Path) -> tuple[EvalReport, EvalReport]:
    initial = run_evaluation(db, golden_dir=tmp_path)
    a, b, c = initial.cases
    previous = save_evaluation(
        db,
        initial.model_copy(
            update={
                "id": new_id(),
                "model": "model-a",
                "passed": 2,
                "cases": [
                    a,
                    b.model_copy(update={"passed": False, "failures": ["old failure"]}),
                    c,
                ],
                "total_tokens": 100,
                "total_cost_usd": Decimal("0.10"),
                "total_latency_ms": 200,
            }
        ),
    )
    current = save_evaluation(
        db,
        initial.model_copy(
            update={
                "id": new_id(),
                "model": "model-b",
                "passed": 2,
                "cases": [
                    a.model_copy(update={"passed": False, "failures": ["new failure"]}),
                    b,
                    c,
                ],
                "total_tokens": 120,
                "total_cost_usd": Decimal("0.12"),
                "total_latency_ms": 150,
            }
        ),
    )
    return previous, current


def test_saved_comparison_reports_regressions_fixes_deltas_without_running_models(
    db: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A/B orientation is A=previous, B=current, and regression produces exit 1."""
    _suite(tmp_path)
    previous, current = _comparison_reports(db, tmp_path)
    expected = diff_evaluations(current, previous)
    assert [case.case_id for case in expected.regressed] == ["a"]
    assert [case.case_id for case in expected.fixed] == ["b"]
    monkeypatch.setattr(
        "datakeel.harness.evaluation.run_evaluation",
        lambda *_args, **_kwargs: pytest.fail("Comparison reran a model"),
    )
    markdown = tmp_path / "compare.md"
    with pytest.raises(SystemExit, match="1"):
        evaluate(
            db,
            json_output=True,
            options=EvaluationOptions(
                compare=(previous.id, current.id),
                markdown=markdown,
            ),
        )
    difference = json.loads(capsys.readouterr().out)
    assert difference["token_delta"] == 20
    assert Decimal(difference["cost_delta"]) == Decimal("0.02")
    text = markdown.read_text()
    assert "model-a | model-b" in text
    assert "| Latency ms | 200.0 | 150.0 | -50.0 |" in text
    assert "Regressions: 1; fixes: 1" in text


def test_old_reports_keep_unknown_latency_and_added_removed_cases_explicit(
    db: Database,
    tmp_path: Path,
) -> None:
    """Old JSON payloads load with unknown metadata rather than fabricated zero timings."""
    _suite(tmp_path)
    report = run_evaluation(db, golden_dir=tmp_path)
    old_payload = report.model_dump(mode="json", exclude={"model", "total_latency_ms"})
    for case in old_payload["cases"]:
        case.pop("latency_ms")
    previous = type(report).model_validate(old_payload)
    current = report.model_copy(update={"cases": report.cases[1:]})
    markdown = evaluation_markdown(current, previous)
    assert "unknown" in markdown
    assert "| a | removed |" in markdown
    assert "| a | added |" in evaluation_markdown(previous, current)


def test_compare_rejects_filters_instead_of_silently_ignoring_them(db: Database) -> None:
    """Saved comparison IDs cannot be mixed with run-time slice or model options."""
    args = cli.parser().parse_args(["eval", "--compare", "a", "b", "--case", "c"])
    with pytest.raises(SystemExit, match="cannot be combined"):
        dispatch(db, args)


def test_model_provider_mismatch_fails_before_a_golden_runs(db: Database, tmp_path: Path) -> None:
    """A live model name cannot accidentally run under the offline provider's identity."""
    _suite(tmp_path)
    with pytest.raises(ValidationError, match="provider must match"):
        run_evaluation(db, golden_dir=tmp_path, model="gpt-4.1-mini")


def test_comparison_to_same_saved_run_is_readable_and_passes(
    db: Database,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The public compare grammar renders a neutral A/B table and does not save a new run."""
    _suite(tmp_path)
    report = run_evaluation(db, golden_dir=tmp_path, case_ids=("a",))
    args = cli.parser().parse_args(["eval", "--compare", report.id, report.id])
    dispatch(db, args)
    text = capsys.readouterr().out
    assert "Regressions: 0; fixes: 0" in text
    assert "still_passing" in text
