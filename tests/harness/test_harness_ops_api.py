# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Operational views compare generated reports and real durable metering records."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

import pytest

from datakeel.agent.models import AgentEvent
from datakeel.agent.service import create_conversation
from datakeel.api.app import create_app
from datakeel.core.agent_models import ConversationCreate
from datakeel.core.harness_eval import EvalCaseResult, EvalReport
from datakeel.core.harness_models import ModelCallTrace, TokenSegment, TokenUsage
from datakeel.core.models import JsonDocument, utcnow
from datakeel.storage import conversation_store
from datakeel.storage.conversation_rows import ConversationRow
from datakeel.storage.harness_evaluations import list_evaluations, save_evaluation
from datakeel.storage.harness_ops import diff_evaluations
from datakeel.storage.harness_rows import EvalRunRow, ModelCallTraceRow
from datakeel.storage.tool_rows import ToolInvocationRow
from tests.asgi_client import TestClient

if TYPE_CHECKING:
    from datakeel.storage.database import Database


def _case(identifier: str, *, passed: bool, tokens: int = 10) -> EvalCaseResult:
    return EvalCaseResult(
        id=identifier,
        passed=passed,
        failures=[] if passed else [f"{identifier}: expected tool"],
        tool_sequence=[],
        action_types=[],
        operations=[],
        final_answer="",
        stop_reasons=[],
        turns=1,
        tokens=tokens,
        cost_usd=Decimal(tokens) / 1000,
    )


def _report(identifier: str, cases: list[EvalCaseResult]) -> EvalReport:
    return EvalReport(
        id=identifier,
        provider="fake",
        suite_digest=identifier,
        created_at=utcnow(),
        passed=sum(case.passed for case in cases),
        total=len(cases),
        cases=cases,
        total_tokens=sum(case.tokens for case in cases),
        total_cost_usd=sum((case.cost_usd for case in cases), start=Decimal(0)),
    )


def test_evaluation_history_compares_ids_and_precise_deltas(db: Database) -> None:
    """Regressions, fixes, additions and removals remain distinct even after reordering."""
    before = save_evaluation(
        db,
        _report(
            "before",
            [
                _case("z", passed=True),
                _case("a", passed=True),
                _case("fixed", passed=False),
                _case("failing", passed=False),
                _case("passing", passed=True),
                _case("removed", passed=True),
            ],
        ),
    )
    after = save_evaluation(
        db,
        _report(
            "after",
            [
                _case("passing", passed=True),
                _case("failing", passed=False),
                _case("fixed", passed=True),
                _case("z", passed=False, tokens=25),
                _case("a", passed=False),
                _case("added", passed=False),
            ],
        ),
    )
    with TestClient(create_app(db)) as client:
        history = client.get("/api/harness/evaluations").json()
        assert [run["id"] for run in history] == [after.id, before.id]
        assert len(client.get("/api/harness/evaluations?limit=1").json()) == 1
        response = client.get(f"/api/harness/evaluations/{after.id}/diff")
        assert response.status_code == 200
        diff = response.json()
        assert diff["previous_id"] == before.id
        assert [case["case_id"] for case in diff["regressed"]] == ["a", "z"]
        assert diff["regressed"][1]["token_delta"] == 15
        assert Decimal(diff["regressed"][1]["cost_delta"]) == Decimal("0.015")
        assert diff["regressed"][0]["current_failures"] == ["a: expected tool"]
        assert [case["case_id"] for case in diff["fixed"]] == ["fixed"]
        assert [case["case_id"] for case in diff["unchanged_failed"]] == ["failing"]
        assert diff["suite_digest_changed"] is True
        assert diff["token_delta"] == 15
        assert Decimal(diff["cost_delta"]) == Decimal("0.015")
        assert diff["passed_delta"] == -2
        states = {case["case_id"]: case["status"] for case in diff["cases"]}
        assert states["added"] == "added"
        assert states["removed"] == "removed"
        assert states["passing"] == "still_passing"
        assert (
            client.get(f"/api/harness/evaluations/{before.id}/diff?against={after.id}").json()[
                "previous_id"
            ]
            == after.id
        )
    assert len(list_evaluations(db)) == 2


def test_empty_history_first_run_and_invalid_ids_have_explicit_semantics(db: Database) -> None:
    """Missing baselines do not invent deltas and explicit invalid IDs return 404."""
    with TestClient(create_app(db)) as client:
        assert client.get("/api/harness/evaluations").json() == []
        assert client.get("/api/harness/evaluations/missing/diff").status_code == 404
        first = save_evaluation(db, _report("first", [_case("new", passed=False)]))
        diff = client.get(f"/api/harness/evaluations/{first.id}/diff").json()
        assert diff["previous_id"] is None
        assert diff["token_delta"] is diff["passed_delta"] is diff["cost_delta"] is None
        assert diff["regressed"] == diff["fixed"] == diff["unchanged_failed"] == []
        assert diff["cases"][0]["status"] == "added"
        assert (
            client.get(f"/api/harness/evaluations/{first.id}/diff?against=missing").status_code
            == 404
        )
        assert client.get(f"/api/harness/evaluations/{first.id}/diff?against=").status_code == 404
        for limit in (0, 101):
            assert client.get(f"/api/harness/evaluations?limit={limit}").status_code == 422


def _trace(db: Database, owner: str, reason: str, *, exceeded: bool = False) -> None:
    trace = ModelCallTrace(
        id=f"trace-{owner}-{reason}",
        reservation_id=f"reservation-{owner}-{reason}",
        conversation_id=owner,
        turn=1,
        model="fake-demo",
        provider="fake",
        segments=[TokenSegment(name="system", tokens=100)],
        usage=TokenUsage(input_tokens=100, cache_read_tokens=30, cache_write_tokens=20),
        latency_ms=10,
        stop_reason=reason,
        tool_calls=0,
        cost_usd=Decimal("0.001"),
        price_version="test",
        created_at=utcnow(),
        budget_exceeded=exceeded,
    )
    with db.session() as session:
        session.add(
            ModelCallTraceRow(
                id=trace.id,
                reservation_id=trace.reservation_id,
                conversation_id=owner,
                accounting_conversation_id=owner,
                model=trace.model,
                day="2026-01-01",
                cost_nanos=1000000,
                payload=trace.model_dump(mode="json"),
            )
        )
        session.commit()


def _stops(db: Database, owner: str, reasons: list[str]) -> None:
    conversation = conversation_store.get(db, owner)
    events = [
        JsonDocument.model_validate(
            AgentEvent(
                event="stopped",
                stop_reason=reason,
                conversation_id=owner,
            ).model_dump(mode="json")
        )
        for reason in reasons
    ]
    with db.session() as session:
        row = session.get(ConversationRow, owner)
        assert row is not None
        row.payload = conversation.model_copy(update={"events": events}).model_dump(mode="json")
        session.commit()


def _tools(db: Database, owner: str) -> None:
    with db.session() as session:
        for index, (status, duration) in enumerate(
            [("SUCCEEDED", 10), ("FAILED", 30), ("RUNNING", 999)]
        ):
            session.add(
                ToolInvocationRow(
                    id=str(index),
                    name="read",
                    actor="local",
                    session_id=owner,
                    parameters_summary={"digest": "test", "keys": []},
                    status=status,
                    elapsed_ms=duration,
                    completed_at=None if status == "RUNNING" else 1,
                )
            )
        session.add(
            ToolInvocationRow(
                id="standalone",
                name="standalone",
                actor="local",
                parameters_summary={"digest": "test", "keys": []},
            )
        )
        session.commit()


def test_ops_counts_runtime_stops_inclusive_cache_and_completed_tool_latency(db: Database) -> None:
    """Read actual reasons, avoid trace/event duplication and exclude running spans from p95."""
    owner = create_conversation(db, ConversationCreate()).id
    other = create_conversation(db, ConversationCreate()).id
    reasons = [
        "repeated_call",
        "ping_pong",
        "tool_failures",
        "no_progress",
        "canary_leak",
        "budget_exceeded",
        "max_turns",
        "approval_required",
    ]
    _stops(db, owner, reasons)
    for reason in reasons:
        _trace(db, owner, reason, exceeded=reason == "budget_exceeded")
    _trace(db, other, "stop")
    _tools(db, owner)
    with TestClient(create_app(db)) as client:
        result = client.get(f"/api/harness/ops?conversation_id={owner}").json()
        assert result["window_calls"] == 8
        assert result["cache"] == {
            "total_input_tokens": 800,
            "cache_read_tokens": 240,
            "cache_write_tokens": 160,
            "cache_hit_ratio": 0.3,
        }
        assert result["guardrails"] == {
            "loop_guard_blocks": 4,
            "canary_blocks": 1,
            "budget_blocks": 1,
            "max_turn_stops": 1,
            "approval_pauses": 1,
        }
        metric = result["tools"][0]
        assert metric == {
            "name": "read",
            "calls": 3,
            "succeeded": 1,
            "failed": 1,
            "failure_rate": 1 / 3,
            "avg_latency_ms": 20.0,
            "p95_latency_ms": 30.0,
        }
        all_ops = client.get("/api/harness/ops").json()
        assert all_ops["window_calls"] == 9
        assert [tool["name"] for tool in all_ops["tools"]] == ["read", "standalone"]
        assert all_ops["tools"][1]["p95_latency_ms"] == 0


@pytest.mark.parametrize("query", ["", "?conversation_id=missing"])
def test_ops_empty_window_has_zero_cache_ratio(db: Database, query: str) -> None:
    """An empty denominator produces a finite zero ratio."""
    with TestClient(create_app(db)) as client:
        response = client.get(f"/api/harness/ops{query}")
        assert response.status_code == 200
        assert response.json()["cache"]["cache_hit_ratio"] == 0.0
        assert response.json()["tools"] == []


def test_diff_unchanged_suite_and_removed_values_are_not_fabricated() -> None:
    """Removed cases have no current measurements; identical runs have exact zero deltas."""
    previous = _report("same", [_case("removed", passed=False)])
    current = previous.model_copy(update={"id": "next", "cases": []})
    diff = diff_evaluations(current, previous)
    assert diff.suite_digest_changed is False
    assert diff.cases[0].current_passed is diff.cases[0].token_delta is None
    assert diff_evaluations(previous, previous).cost_delta == Decimal(0)


def test_pre_call_budget_rejections_and_nearest_rank_p95_use_stored_evidence(db: Database) -> None:
    """A rejection without a trace remains visible; p95 is not just the maximum."""
    owner = create_conversation(db, ConversationCreate()).id
    _stops(db, owner, ["budget_exceeded", "budget_exceeded"])
    with db.session() as session:
        for duration in range(1, 21):
            session.add(
                ToolInvocationRow(
                    id=f"span-{duration}",
                    name="sample",
                    actor="local",
                    session_id=owner,
                    parameters_summary={"digest": "sample", "keys": []},
                    status="SUCCEEDED",
                    elapsed_ms=duration,
                    completed_at=1,
                )
            )
        session.commit()
    with TestClient(create_app(db)) as client:
        result = client.get(f"/api/harness/ops?conversation_id={owner}").json()
        assert result["window_calls"] == 0
        assert result["guardrails"]["budget_blocks"] == 2
        assert result["tools"][0]["p95_latency_ms"] == 19
        assert result["tools"][0]["avg_latency_ms"] == 10.5


def test_trace_budget_flag_does_not_hide_its_independent_stop_reason(db: Database) -> None:
    """An over-budget call can carry independent guard evidence in the same trace."""
    owner = create_conversation(db, ConversationCreate()).id
    _trace(db, owner, "canary_leak", exceeded=True)
    with TestClient(create_app(db)) as client:
        result = client.get(f"/api/harness/ops?conversation_id={owner}").json()
        assert result["guardrails"]["budget_blocks"] == 1
        assert result["guardrails"]["canary_blocks"] == 1


@pytest.mark.parametrize("provider", ["ask", "evidence"])
def test_golden_history_and_diff_exclude_other_report_types(db: Database, provider: str) -> None:
    """An explicit shared-table ID cannot decode another benchmark as a golden report."""
    with db.session() as session:
        session.add(EvalRunRow(id="other", provider=provider, suite_digest="other", payload={}))
        session.commit()
    save_evaluation(db, _report("golden", [_case("case", passed=True)]))
    with TestClient(create_app(db)) as client:
        assert [run["id"] for run in client.get("/api/harness/evaluations").json()] == ["golden"]
        assert client.get("/api/harness/evaluations/other/diff").status_code == 404
        assert client.get("/api/harness/evaluations/golden/diff?against=other").status_code == 404
