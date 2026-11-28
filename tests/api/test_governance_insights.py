# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise the read-only Agent Ops projections through the application's HTTP boundary."""

from __future__ import annotations

import hashlib
import re
from contextlib import contextmanager
from decimal import Decimal
from typing import TYPE_CHECKING

import pytest
from opentelemetry.trace import format_span_id, format_trace_id
from sqlalchemy import event

from datakeel.actions.models import ExecuteRequest
from datakeel.actions.service import execute_plan, prepare_action
from datakeel.agent.providers import FakeProvider
from datakeel.api.app import create_app
from datakeel.core.agent_models import Conversation, ConversationCreate
from datakeel.core.flow_policy_models import ExactSet, IntRange, PolicySnapshot, TaskCapability
from datakeel.core.models import JsonDocument, new_id
from datakeel.harness.otel_spans import to_readable
from datakeel.harness.trace_tree import execution_spans
from datakeel.harness.trace_tree_facts import load_groups
from datakeel.storage.conversation_store import store
from datakeel.storage.harness_rows import ModelCallTraceRow
from datakeel.storage.identity_sessions import bind_session_actor
from tests.asgi_client import TestClient
from tests.harness.test_trace_tree_fixtures import history, snapshot

if TYPE_CHECKING:
    from collections.abc import Generator

    from opentelemetry.trace import SpanContext

    from datakeel.storage.database import Database

TRACE = "/api/harness/trace-tree"
POLICY = "/api/harness/flow-policy/preview"
ROUTING = "/api/harness/routing/calibrate-preview"


def _hash(value: str) -> str:
    return "sha256:" + hashlib.sha256(value.encode()).hexdigest()


def _otlp_key(context: SpanContext) -> str:
    return f"{format_trace_id(context.trace_id)}/{format_span_id(context.span_id)}"


@contextmanager
def _read_client(db: Database, actor: str = "local") -> Generator[TestClient]:
    app = create_app(db)
    provider = FakeProvider([])
    app.state.agent_provider = provider

    def require_read(_conn: object, _cursor: object, sql: str, *_rest: object) -> None:
        statement = sql.lstrip().upper()
        assert statement.startswith(("SELECT ", "WITH ")), sql
        assert not re.search(r"\b(INSERT|UPDATE|DELETE|MERGE)\b", statement), sql

    with TestClient(app, headers={"X-Datakeel-Actor": actor}) as client:
        event.listen(db.engine, "before_cursor_execute", require_read)
        try:
            yield client
        finally:
            event.remove(db.engine, "before_cursor_execute", require_read)
        assert provider.requests == []


def test_tree_preserves_hierarchy_links_and_one_charge_per_call(db: Database) -> None:
    """Match persisted calls and delegation IDs without publishing transcript or invocation data."""
    facts = history(db)
    with _read_client(db) as client:
        before = snapshot(db)
        response = client.get(f"{TRACE}/{facts.root}")
        assert response.status_code == 200, response.text
        assert client.get(f"{TRACE}/{facts.root}").json() == response.json()
    assert snapshot(db) == before
    secrets = (*facts.secrets, facts.root, facts.reviewer, facts.analyst, *facts.delegates)
    assert all(secret not in response.text for secret in secrets)
    spans = response.json()["spans"]
    nodes = {span["id"]: span for span in spans}
    assert len(nodes) == len(spans)
    for group in load_groups(db, facts.root):
        for span in execution_spans(group):
            exported = to_readable(span)
            assert exported.context is not None
            node = nodes[_otlp_key(exported.context)]
            assert node["parent_id"] == (_otlp_key(exported.parent) if exported.parent else None)
            assert node["links"] == [_otlp_key(link.context) for link in exported.links]
    assert all(("billing" in span) == (span["kind"] == "model") for span in spans)
    (root,) = [span for span in spans if span["parent_id"] is None]
    assert root["kind"] == "root"
    assert root["duration_ms"] == 20_000
    by_source = {(span["kind"], span["correlation_id"]): span for span in spans}
    parent = by_source["agent", _hash(facts.root)]
    assert parent["parent_id"] == root["id"]
    for agent, dispatch in zip((facts.analyst, facts.reviewer), facts.delegates, strict=True):
        child, tool = by_source["agent", _hash(agent)], by_source["tool", _hash(dispatch)]
        assert child["parent_id"] == tool["parent_id"] == parent["id"]
        assert child["links"] == [tool["id"]]
    failed = by_source["tool", _hash(facts.failed)]
    assert failed["parent_id"] == by_source["agent", _hash(facts.analyst)]["id"]
    assert (failed["status"], failed["duration_ms"]) == ("error", 7000)
    events = {
        (span["correlation_id"], event["correlation_id"]): event["name"]
        for span in spans
        for event in span.get("events", [])
    }
    assert events[_hash(facts.reviewer), _hash(facts.pending)] == "datakeel.tool.started"
    assert events[_hash(facts.root), _hash(facts.audit)] == "datakeel.audit"
    assert sum(span["kind"] == "model" for span in spans) == len(facts.models)
    for call in facts.models:
        model = by_source["model", _hash(call.id)]
        assert model["billing"] == {
            "cost_nanos": str(int(call.cost_usd.scaleb(9))),
            "accounted_tokens": call.accounted_tokens,
            "status": call.billing_status,
        }
        assert model["duration_ms"] == call.latency_ms
        assert call.id not in response.text


def test_tree_checks_selected_session_and_descendants(db: Database) -> None:
    """A foreign child may not be disclosed via its accessible parent or a direct lookup."""
    facts = history(db)
    empty = store(db, Conversation(id=new_id(), config=ConversationCreate()))
    bind_session_actor(db, facts.reviewer, "other")
    with _read_client(db) as client:
        assert client.get(f"{TRACE}/{empty.id}").json() == {"spans": []}
        assert client.get(f"{TRACE}/missing").status_code == 404
        analyst = client.get(f"{TRACE}/{facts.analyst}")
        assert analyst.status_code == 200, analyst.text
        assert _hash(facts.reviewer) not in analyst.text
        assert [s["correlation_id"] for s in analyst.json()["spans"] if s["kind"] == "model"] == [
            _hash(facts.models[1].id)
        ]
        for identifier in (facts.root, facts.reviewer):
            response = client.get(f"{TRACE}/{identifier}")
            assert response.status_code == 403, response.text
            assert _hash(facts.reviewer) not in response.text


def test_invalid_stored_trace_never_echoes_raw_validation_input(db: Database) -> None:
    """A malformed durable record must not leak its contents through a validation error."""
    owner = store(db, Conversation(id=new_id(), config=ConversationCreate()))
    marker = "raw-test-content"
    with db.session() as session:
        session.add(
            ModelCallTraceRow(
                id=new_id(),
                reservation_id=new_id(),
                conversation_id=owner.id,
                model="fixture",
                day="2026-01-01",
                cost_nanos=0,
                payload={"turn": marker},
            )
        )
        session.commit()
    with _read_client(db) as client:
        response = client.get(f"{TRACE}/{owner.id}")
    assert response.status_code == 422
    assert marker not in response.text


def _snapshot(actor: str = "local") -> PolicySnapshot:
    dataset = ExactSet(path=("dataset_id",), values=("preview-data", "other-data"))
    read = TaskCapability(
        tool="search_files",
        arguments=(dataset, IntRange(path=("limit",), lower=1, upper=10)),
    )
    write = TaskCapability(tool="save_metadata", arguments=(dataset,))
    return PolicySnapshot(
        task_id="preview-task",
        actor=actor,
        dataset_id="preview-data",
        capabilities=(read, write),
    )


def _policy_body(snapshot: PolicySnapshot, name: str, **arguments: object) -> dict[str, object]:
    return {
        "snapshot": snapshot.model_dump(mode="json"),
        "call": {"name": name, "arguments": arguments},
        "origin": {"trust": "input", "allowed_sinks": [name]},
    }


def test_flow_policy_decisions_intersection_and_cross_dataset_write(db: Database) -> None:
    """A proposal may take away a call but cannot introduce a capability or widen a dataset."""
    policy = _snapshot()
    body = _policy_body(policy, "search_files", dataset_id="preview-data", limit=9)
    read = TaskCapability(
        tool="search_files",
        arguments=(
            ExactSet(path=("dataset_id",), values=("preview-data",)),
            IntRange(path=("limit",), lower=1, upper=3),
        ),
    )
    proposal = policy.model_copy(update={"capabilities": (read, TaskCapability(tool="run_job"))})
    with _read_client(db) as client:
        before = snapshot(db)
        ok = client.post(POLICY, json=body)
        assert ok.status_code == 200, ok.text
        assert ok.json()["decision"] == {"allowed": True, "reason": "allowed"}
        tightened = client.post(POLICY, json={**body, "proposal": proposal.model_dump(mode="json")})
        assert tightened.status_code == 200, tightened.text
        data = tightened.json()
        assert data["before_decision"] == ok.json()["decision"]
        assert data["decision"] == {"allowed": False, "reason": "flow_arguments"}
        assert set(data["before"]["tools"]) == {"search_files", "save_metadata"}
        assert data["after"]["tools"] == ["search_files"]
        denied = client.post(
            POLICY, json=_policy_body(policy, "save_metadata", dataset_id="other-data")
        )
        assert denied.status_code == 200, denied.text
        assert denied.json()["decision"] == {"allowed": False, "reason": "flow_arguments"}
        assert "other-data" not in denied.text
    assert snapshot(db) == before


def _sample(
    family: str, score: float, prediction: str, cheap: str = "read", strong: str = "read"
) -> dict[str, object]:
    return {
        "family": family,
        "truth": "read",
        "score": score,
        "cheap_prediction": prediction,
        "strong_prediction": "read",
        "cheap_samples": ["read", "write"] if cheap == "split" else [cheap] * 2,
        "strong_samples": ["read", "write"] if strong == "split" else [strong] * 2,
    }


def _routing_body() -> dict[str, object]:
    return {
        "vocabulary": ["read", "write", "NONE"],
        "calibration": [
            _sample("fit-a", 0.1, "read"),
            _sample("fit-b", 0.4, "write"),
            _sample("fit-c", 0.6, "read"),
            _sample("fit-d", 0.9, "write"),
        ],
        "evaluation": [
            _sample("eval-a", 0.2, "write", "write"),
            _sample("eval-b", 0.9, "read", "split", "split"),
            _sample("eval-c", 0.1, "read", "split"),
        ],
        "alpha": "0.4",
        "cheap_cost": "0.1",
        "strong_cost": "1.2",
    }


@pytest.mark.usefixtures("offline_network")
def test_calibration_pools_inversions_and_scores_only_held_out_cases(db: Database) -> None:
    """Check denominators, each reached batch cost, and the finite-sample abstention fallback."""
    body = _routing_body()
    with _read_client(db) as client:
        before = snapshot(db)
        response = client.post(ROUTING, json=body)
        assert response.status_code == 200, response.text
        assert client.post(ROUTING, json=body).json() == response.json()
        fallback = client.post(ROUTING, json={**body, "alpha": "0.01"})
        assert fallback.status_code == 200, fallback.text
    assert snapshot(db) == before
    report = response.json()
    assert report["endpoints"] == [0.1, 0.6, 0.9]
    assert report["rates"] == [0, 0.5, 1]
    metrics = report["metrics"]
    assert metrics["tier_calls"] == [3, 2]
    assert metrics["samples"] == metrics["calibration_count"] == 3
    assert metrics["accepted"] == 2
    assert metrics["joint_accepted_error_rate"] == pytest.approx(1 / 3)
    assert metrics["selective_error"] == 0.5
    assert metrics["abstention_rate"] == pytest.approx(1 / 3)
    assert metrics["brier_score"] == pytest.approx(5 / 12)
    assert metrics["ece"] == 0.5
    assert Decimal(metrics["expected_cost"]) == Decimal("0.9")
    assert Decimal(metrics["always_strong_cost"]) == Decimal("1.2")
    assert fallback.json()["metrics"]["abstention_rate"] == 1
    assert Decimal(fallback.json()["metrics"]["expected_cost"]) == Decimal("1.3")


def test_previews_with_registered_identity_bind_the_policy_actor(db: Database) -> None:
    """Bind simulated policy checks to the caller even after registration."""
    plan = prepare_action(
        db,
        "manage_users",
        JsonDocument({"request_id": new_id(), "operation": "create", "user_id": "operator"}),
    )
    execute_plan(db, plan.id, ExecuteRequest(plan_digest=plan.plan_digest))
    with _read_client(db, "operator") as client:
        before = snapshot(db)
        for actor, reason in (("operator", "allowed"), ("local", "flow_actor")):
            payload = _policy_body(
                _snapshot(actor), "search_files", dataset_id="preview-data", limit=1
            )
            response = client.post(POLICY, json=payload)
            assert response.status_code == 200, response.text
            assert response.json()["decision"] == {"allowed": reason == "allowed", "reason": reason}
        assert client.post(ROUTING, json=_routing_body()).status_code == 200
    assert snapshot(db) == before


def test_previews_reject_invalid_and_unbounded_inputs(db: Database) -> None:
    """Reject invalid scopes, unknown properties, split leakage, overlong batches and bad prices."""
    policy = _snapshot()
    body = _policy_body(policy, "save_metadata", dataset_id="preview-data")
    foreign = policy.model_copy(update={"task_id": "another-task"})
    marker = "private-test-content"
    with _read_client(db) as client:
        before = snapshot(db)
        for patch in (
            {"origin": {"trust": "system", "allowed_sinks": ["save_metadata"]}},
            {"call": {"name": "save_metadata", "payload": marker}},
            {"proposal": foreign.model_dump(mode="json")},
            {"unknown": 1},
        ):
            response = client.post(POLICY, json={**body, **patch})
            assert response.status_code == 422
            assert marker not in response.text
        row = _sample("eval-unique", 0.5, "read")
        invalid_routing: tuple[dict[str, object], ...] = (
            {"cheap_cost": "-1"},
            {"alpha": "1"},
            {"calibration": []},
            {"evaluation": [row, row]},
            {"evaluation": [_sample("fit-b", 0.5, "read")]},
            {"evaluation": [{**row, "score": 1.1}]},
            {"evaluation": [{**row, "cheap_samples": [marker, "NONE"]}]},
            {"evaluation": [{**row, "cheap_samples": ["read"] * 65}]},
            {"evaluation": [{**row, "payload": marker}]},
            {"unknown": 1},
        )
        for patch in invalid_routing:
            response = client.post(ROUTING, json={**_routing_body(), **patch})
            assert response.status_code == 422
            assert marker not in response.text
    assert snapshot(db) == before
