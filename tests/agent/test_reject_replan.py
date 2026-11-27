# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Replanning consumes database rejections and preserves valid provider tool exchanges."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

import pytest

from datakeel.actions.models import ApprovalDecision
from datakeel.actions.service import approve_plan, list_runs
from datakeel.agent.memory import conversation_views
from datakeel.agent.providers import FakeProvider
from datakeel.agent.service import get_conversation, list_conversations
from datakeel.api.app import create_app
from datakeel.core.agent_models import ChatMessage, ModelResponse
from datakeel.core.errors import AuthorizationError
from datakeel.runtime.graph import AgentGraph
from datakeel.storage import conversation_store
from datakeel.storage.conversation_authorization import (
    REPLAN_DENIAL_AUDIT_ID,
    authorize_rejected_replan,
    list_audit,
)
from tests.agent.test_agent_hotpath_queries import _queries, _reads
from tests.agent.test_resume import pause_deletion
from tests.api.test_agent import events
from tests.asgi_client import TestClient

if TYPE_CHECKING:
    from datakeel.datasets.views import DatasetView
    from datakeel.storage.database import Database


@pytest.mark.parametrize("status", ["PREPARED", "APPROVED", "foreign", "missing", "not_pending"])
def test_forged_replan_when_not_rejected_is_forbidden_and_audited(
    db: Database,
    dataset: DatasetView,
    status: Literal["PREPARED", "APPROVED", "foreign", "missing", "not_pending"],
) -> None:
    """HTTP input cannot substitute a rejection or select another conversation's plan."""
    conversation_id, plan = pause_deletion(db, dataset.id)
    requested = plan
    if status == "foreign":
        _, requested = pause_deletion(db, dataset.id)
    if status in {"APPROVED", "foreign", "not_pending"}:
        approve_plan(
            db,
            requested.id,
            ApprovalDecision(
                approve=status == "APPROVED", plan_digest=requested.plan_digest, reason="DB reason"
            ),
        )
    if status == "not_pending":
        AgentGraph(db, conversation_id, "unused", None).saver.delete_thread(conversation_id)
    before = get_conversation(db, conversation_id)
    provider = FakeProvider([])
    app = create_app(db)
    app.state.agent_provider = provider
    with TestClient(app) as client:
        response = client.post(
            f"/api/agent/conversations/{conversation_id}/reject-replan",
            json={"plan_id": "missing" if status == "missing" else requested.id},
        )
    assert response.status_code == 403, response.text
    assert list_audit(db, conversation_id)[-1].kind == "REJECTED_REPLAN_DENIED"
    assert provider.requests == []
    assert get_conversation(db, conversation_id).messages == before.messages
    assert list_runs(db) == []


def test_rejected_replan_when_authorized_pairs_feedback_and_starts_fresh_turn(
    db: Database,
    dataset: DatasetView,
) -> None:
    """Preserve every exchange while telling the next model the recorded human reason."""
    conversation_id, plan = pause_deletion(db, dataset.id)
    reason = "Keep the original files; create a selected version instead."
    approve_plan(
        db, plan.id, ApprovalDecision(approve=False, plan_digest=plan.plan_digest, reason=reason)
    )
    old_graph = AgentGraph(db, conversation_id, "unused", None)
    snapshot = old_graph.graph.get_state(old_graph.config)
    old_checkpoint = snapshot.config
    assert old_graph.pending_plan() == plan.id
    provider = FakeProvider(
        [ModelResponse(content="I will preserve originals and prepare a version.")]
    )
    app = create_app(db)
    app.state.agent_provider = provider
    with TestClient(app) as client:
        view = client.get(f"/api/agent/conversations/{conversation_id}").json()
        assert view["rejection_reasons"][plan.id] == reason
        response = client.post(
            f"/api/agent/conversations/{conversation_id}/reject-replan",
            json={"plan_id": plan.id, "guidance": "Use a read-only preview first."},
        )
        assert [event.event for event in events(response)] == ["text", "done"]
        denied = client.post(
            f"/api/agent/conversations/{conversation_id}/resume",
            json={"plan_id": plan.id, "idempotency_key": "rejected-resume"},
        )
        assert denied.status_code == 403
    after = get_conversation(db, conversation_id)
    feedback = after.messages[-3]
    assert feedback.role == "tool"
    assert feedback.name == after.messages[-4].tool_calls[0].name
    assert feedback.tool_call_id == after.messages[-4].tool_calls[0].id
    assert f"approval_rejected: {reason}" in feedback.content
    assert plan.id in after.messages[-2].content
    assert reason in after.messages[-2].content
    assert "read-only preview" in after.messages[-2].content
    assert_tool_pairs(provider.requests[0].messages)
    assert old_checkpoint is not None
    assert old_graph.saver.get_tuple(old_checkpoint) is None
    assert old_graph.pending_plan() == ""
    assert list_runs(db) == []
    audit = [entry for entry in list_audit(db, conversation_id) if entry.kind == "REJECTED_REPLAN"]
    assert len(audit) == 1
    assert audit[0].reason == reason
    assert after.events[-1].event == "done"


def test_authorizer_when_pending_plan_is_missing_audits_before_raising(
    db: Database,
    dataset: DatasetView,
) -> None:
    """A corrupt pending identity cannot bypass the real plan lookup."""
    conversation_id, _ = pause_deletion(db, dataset.id)
    with pytest.raises(AuthorizationError):
        authorize_rejected_replan(db, conversation_id, "missing", "missing")
    assert list_audit(db, conversation_id)[-1].kind == "REJECTED_REPLAN_DENIED"


def assert_tool_pairs(messages: list[ChatMessage]) -> None:
    """Require every assistant tool call to close exactly once before any new turn."""
    outstanding: set[str] = set()
    for message in messages:
        if message.tool_calls:
            assert not outstanding
            outstanding.update(call.id for call in message.tool_calls)
        elif message.role == "tool":
            assert message.tool_call_id in outstanding
            outstanding.remove(message.tool_call_id)
        else:
            assert not outstanding
    assert not outstanding


def test_replan_when_conversation_missing_uses_hidden_durable_denial_audit(db: Database) -> None:
    """Unknown identities return 403 and retain an audit despite the existing conversation FK."""
    with TestClient(create_app(db)) as client:
        for _ in range(2):
            response = client.post(
                "/api/agent/conversations/missing-session/reject-replan",
                json={"plan_id": "missing-plan"},
            )
            assert response.status_code == 403
    audit = list_audit(db, REPLAN_DENIAL_AUDIT_ID)
    assert len(audit) == 2
    assert all(entry.kind == "REJECTED_REPLAN_DENIED" for entry in audit)
    assert all("missing-session" in entry.reason for entry in audit)
    assert list_conversations(db) == []


def test_authorizer_when_rejected_plan_belongs_to_foreign_conversation_denies(
    db: Database,
    dataset: DatasetView,
) -> None:
    """Even a matching forged pending ID cannot borrow a rejected foreign plan."""
    conversation_id, _ = pause_deletion(db, dataset.id)
    _, foreign = pause_deletion(db, dataset.id)
    approve_plan(db, foreign.id, ApprovalDecision(approve=False, plan_digest=foreign.plan_digest))
    with pytest.raises(AuthorizationError):
        authorize_rejected_replan(db, conversation_id, foreign.id, foreign.id)
    assert list_audit(db, conversation_id)[-1].reason == "plan_not_in_conversation"


def test_rejected_pause_reasons_are_batched_across_conversations(
    db: Database,
    dataset: DatasetView,
) -> None:
    """One bounded approval read supplies all active rejected pauses, with no N+1 reads."""
    conversations = []
    for reason in ("Preserve originals", "Narrow the selection"):
        conversation_id, plan = pause_deletion(db, dataset.id)
        approve_plan(
            db,
            plan.id,
            ApprovalDecision(approve=False, plan_digest=plan.plan_digest, reason=reason),
        )
        conversations.append(conversation_store.get(db, conversation_id))
    with _queries(db) as queries:
        views = conversation_views(db, conversations)
    assert len(_reads(queries, "approvals")) == 1
    assert [list(view.rejection_reasons.values()) for view in views] == [
        ["Preserve originals"],
        ["Narrow the selection"],
    ]
