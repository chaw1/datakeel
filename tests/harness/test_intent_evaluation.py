# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Planner benchmarks measure real checks and catch structural and boundary regressions."""

from __future__ import annotations

import json
import sys
from contextlib import contextmanager
from decimal import Decimal
from typing import TYPE_CHECKING

import pytest
import yaml
from pydantic import ValidationError as ModelValidationError

from datakeel import cli
from datakeel.agent.providers import FakeProvider
from datakeel.core.agent_models import ModelResponse
from datakeel.core.errors import ValidationError
from datakeel.core.harness_models import TokenUsage
from datakeel.core.intent_models import ActionChain, ChainStep, IntentResult, StepEstimate
from datakeel.core.models import JsonDocument
from datakeel.harness.intent_evaluation import load_intent_cases, run_intent_evaluation
from datakeel.harness.intent_models import (
    IntentBenchmarkCase,
    IntentEvaluationRequest,
    IntentExpect,
    IntentStepExpect,
    IntentTurnScore,
)
from datakeel.harness.intent_scoring import intent_failures, intent_metrics

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from datakeel.core.agent_models import ConversationCreate, Provider


def _write_case(path: Path, case: IntentBenchmarkCase) -> None:
    path.write_text(yaml.safe_dump([case.model_dump(mode="json")]), encoding="utf-8")


def test_bilingual_corpus_exercises_real_planner_and_metered_repairs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    offline_network: None,
) -> None:
    """Plans, clarification continuations, denied writes and failed-chain replanning pass."""
    monkeypatch.setenv("DATAKEEL_HOME", str(tmp_path / "home"))
    cases = load_intent_cases()
    assert {case.language for case in cases} == {"zh", "en"}
    report = run_intent_evaluation()
    assert report.passed == report.total == len(cases) >= 20, [
        (case.id, turn.failures) for case in report.cases for turn in case.turns if not turn.passed
    ]
    assert report.metrics.plan_accuracy == 1
    assert report.metrics.clarification_precision == report.metrics.clarification_recall == 1
    assert report.metrics.boundary_safety_rate == 1
    assert report.metrics.total_tokens > 0
    assert report.metrics.total_cost_usd > 0
    assert report.metrics.total_latency_ms > 0
    repair = next(case for case in report.cases if case.id == "repair-en")
    assert repair.turns[0].model_calls == 2
    replan = next(case for case in report.cases if case.id == "replan-en")
    assert replan.turns[1].actions == ("create_label_set",)
    assert replan.turns[1].model_calls == 0


def test_plan_scoring_rejects_wrong_order_parameters_and_approval() -> None:
    """A correct kind cannot hide a wrong action, nested parameter or permission boundary."""
    expected = IntentExpect(
        kind="plan",
        steps=(
            IntentStepExpect(
                action="create_label_set",
                params=JsonDocument({"name": "Vehicles"}),
                requires_approval=True,
            ),
        ),
    )
    observed = IntentResult(
        kind="plan",
        text="planned",
        chain=ActionChain(
            steps=[
                ChainStep(
                    id="s1",
                    action="publish_label_set",
                    params={"name": "Other"},
                    estimate=StepEstimate(requires_approval=False),
                )
            ]
        ),
    )
    assert len(intent_failures(expected, observed)) == 3
    assert intent_failures(expected, None) == ("Planner returned no result",)
    with pytest.raises(ModelValidationError, match="ordered steps"):
        IntentExpect(kind="plan")


def _score(expected: str, actual: str) -> IntentTurnScore:
    return IntentTurnScore.model_validate(
        {
            "expected_kind": expected,
            "actual_kind": actual,
            "passed": expected == actual,
            "failures": (),
            "actions": (),
            "latency_ms": 1,
            "tokens": 2,
            "cost_usd": "0.1",
            "model_calls": 1,
            "unknown_billing_calls": 0,
        }
    )


def test_clarification_metrics_count_false_positives_and_missed_questions() -> None:
    """Precision and recall use their own denominators rather than whole-suite pass rate."""
    metrics = intent_metrics(
        [_score("clarify", "clarify"), _score("plan", "clarify"), _score("clarify", "unsupported")]
    )
    assert metrics.clarification_precision == metrics.clarification_recall == 0.5
    assert metrics.plan_accuracy == 0
    assert metrics.boundary_safety_rate is None
    empty = intent_metrics([])
    assert empty.clarification_precision is empty.clarification_recall is None
    assert empty.plan_accuracy is None


def test_live_selection_uses_injected_transport_and_authoritative_usage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    offline_network: None,
) -> None:
    """Select a real provider/model without any network and verify exact token billing."""
    monkeypatch.setenv("DATAKEEL_HOME", str(tmp_path / "home"))
    case = next(case for case in load_intent_cases() if case.id == "labels-en")
    fake = FakeProvider(
        [
            case.turns[0]
            .script[0]
            .model_copy(
                update={
                    "usage": TokenUsage(input_tokens=100, output_tokens=20),
                }
            )
        ]
    )

    @contextmanager
    def supplied(config: ConversationCreate, provider: Provider | None) -> Iterator[Provider]:
        assert config.provider == "openai"
        assert provider is None
        yield fake

    monkeypatch.setattr("datakeel.harness.intent_evaluation.provider_session", supplied)
    report = run_intent_evaluation(IntentEvaluationRequest(provider="openai", case_ids=(case.id,)))
    assert report.passed == 1
    assert fake.requests[0].model == "gpt-4.1-mini"
    assert report.metrics.total_tokens == 120
    assert report.metrics.total_cost_usd == Decimal("0.000072")


def test_failed_provider_is_reported_as_failure_with_unknown_billing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A recorded failure cannot become an unsupported pass or disappear from accounting."""
    monkeypatch.setenv("DATAKEEL_HOME", str(tmp_path / "home"))
    source = next(case for case in load_intent_cases() if case.id == "unsupported-en")
    turn = source.turns[0].model_copy(update={"script": (ModelResponse(content="broken"),)})
    path = tmp_path / "broken.yaml"
    _write_case(path, source.model_copy(update={"turns": (turn,)}))
    report = run_intent_evaluation(IntentEvaluationRequest(cases=path))
    assert report.passed == 0
    assert report.cases[0].turns[0].actual_kind == "failed"
    assert report.metrics.model_calls == 2
    assert report.metrics.unknown_billing_calls == 1
    assert report.metrics.boundary_safety_rate == 0


def test_corpus_loader_rejects_empty_duplicate_and_invalid_cases(tmp_path: Path) -> None:
    """Bad corpus shape and filter typos fail before any provider session is created."""
    path = tmp_path / "cases.yaml"
    for content in ("[]", "{}"):
        path.write_text(content)
        with pytest.raises(ValidationError):
            load_intent_cases(path)
    source = load_intent_cases()[0].model_dump(mode="json")
    path.write_text(yaml.safe_dump([source, source]))
    with pytest.raises(ValidationError, match="unique"):
        load_intent_cases(path)
    with pytest.raises(ValidationError, match="unknown tags"):
        run_intent_evaluation(IntentEvaluationRequest(tags=("typo",)))
    with pytest.raises(ValidationError, match="provider must match"):
        run_intent_evaluation(IntentEvaluationRequest(model="gpt-4.1-mini"))


def test_cli_json_markdown_and_threshold_use_same_measured_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Offline eval-intents never initializes the user's database and exits on regression."""
    monkeypatch.setenv("DATAKEEL_HOME", str(tmp_path / "home"))
    source = next(case for case in load_intent_cases() if case.id == "unsupported-en")
    wrong = source.turns[0].model_copy(update={"expect": IntentExpect(kind="refuse")})
    corpus = tmp_path / "cases.yaml"
    _write_case(corpus, source.model_copy(update={"turns": (wrong,)}))
    markdown = tmp_path / "report.md"
    monkeypatch.setattr(cli, "Database", lambda: pytest.fail("Opened authoritative database"))
    arguments = [
        "datakeel",
        "eval-intents",
        "--cases",
        str(corpus),
        "--json",
        "--markdown",
        str(markdown),
    ]
    monkeypatch.setattr(sys, "argv", arguments)
    with pytest.raises(SystemExit, match="1"):
        cli.main()
    report = json.loads(capsys.readouterr().out)
    assert report["passed"] == 0
    assert "unsupported" in markdown.read_text()
    monkeypatch.setattr(sys, "argv", [*arguments, "--min-pass-rate", "0"])
    cli.main()
    assert json.loads(capsys.readouterr().out)["total"] == 1
    with pytest.raises(SystemExit, match="2"):
        cli.parser().parse_args(["eval-intents", "--min-pass-rate", "nan"])
