# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise the real conversation graph at both sides of the context capacity boundary."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from datakeel.agent.context import assemble
from datakeel.agent.providers import FakeProvider
from datakeel.agent.service import send_message
from datakeel.agent.tools import resident_tools
from datakeel.core.agent_models import (
    ChatMessage,
    Conversation,
    ConversationCreate,
    MessageInput,
    ModelResponse,
    ToolCall,
)
from datakeel.core.context_tokens import estimate_tokens
from datakeel.core.errors import BudgetError
from datakeel.core.harness_models import BudgetLimits
from datakeel.core.models import JsonDocument
from datakeel.harness.service import list_traces
from datakeel.storage import conversation_store
from datakeel.storage.action_reads import list_approvals, list_runs
from datakeel.storage.checkpoint_store import CheckpointQuery, list_checkpoints
from datakeel.storage.conversation_secrets import get_canary
from datakeel.storage.tool_invocations import list_invocations

if TYPE_CHECKING:
    from datakeel.storage.database import Database


def _session(restriction: str) -> Conversation:
    messages = [ChatMessage(role="user", content=restriction)]
    for index in range(16):
        call = ToolCall(id=f"reading-{index}", name="list_datasets")
        messages.extend(
            (
                ChatMessage(role="assistant", tool_calls=[call]),
                ChatMessage(
                    role="tool",
                    name=call.name,
                    tool_call_id=call.id,
                    content="Archived generated observation " * 90,
                ),
            )
        )
    return Conversation(
        id="retention-fixture",
        config=ConversationCreate(budget=BudgetLimits(conversation_tokens=30_000)),
        messages=messages,
    )


def test_unrelated_catalog_rows_do_not_displace_required_context() -> None:
    """A large live catalog can be rediscovered; pin the selected dataset and exact request."""
    request_text = "Retain this audit's scope even if I ask about a different report."
    history = _session(request_text)
    facts = JsonDocument(
        {
            "dataset_id": "active",
            "datasets": [
                {"id": "unrelated", "name": "Long generated catalog name. " * 2000},
                {"id": "active", "name": "Current review"},
            ],
            "plans": [],
            "dry_run": True,
        }
    )
    original = facts.model_dump_json()
    request = assemble(history, [], [], facts)
    assert any(request_text in message.content for message in request.messages)
    workspace = json.loads(request.messages[-1].content)
    assert workspace["dataset_id"] == "active"
    assert workspace["datasets"] == [{"id": "active", "name": "Current review"}]
    assert workspace["dry_run"] is True
    assert facts.model_dump_json() == original
    assert request.max_output_tokens + sum(s.tokens for s in request.segments) <= 30_000


def test_context_capacity_stops_graph_before_provider_or_work_and_replays(db: Database) -> None:
    """An old oversized restriction cannot disappear to make a new side effect possible."""
    private = "Private boundary for record fields. " * 1100
    history = conversation_store.store(db, _session(private))
    provider = FakeProvider([ModelResponse(tool_calls=[ToolCall(name="execute_plan")])])
    turn = MessageInput(content="What time is it?", mode="agent")
    with pytest.raises(BudgetError) as caught:
        assemble(history, resident_tools(), [], JsonDocument({}))
    assert "capacity" in str(caught.value).lower()
    assert private[:50] not in str(caught.value)
    events = list(send_message(db, history.id, turn, provider=provider))
    assert [(event.event, event.stop_reason) for event in events] == [
        ("stopped", "budget_exceeded"),
        ("done", None),
    ]
    assert list(send_message(db, history.id, turn, provider=provider)) == events
    assert not provider.requests
    assert len(provider.script) == 1
    assert not list_traces(db, history.id)
    assert not list_invocations(db, history.id)
    assert not list_approvals(db)
    assert not list_runs(db)
    stored = conversation_store.get(db, history.id)
    assert stored.turns == 0
    assert stored.messages == [*history.messages, ChatMessage(role="user", content=turn.content)]


def test_compacted_graph_meters_sent_pairs_and_keeps_canary_out_of_storage(db: Database) -> None:
    """Charge the actual rendered provider history and keep derived context ephemeral."""
    restriction = "Keep the names of archive reviewers private across future requests."
    history = conversation_store.store(db, _session(restriction))
    canary = get_canary(db, history.id)
    turn = MessageInput(content="How many reports are there?", mode="agent")
    provider = FakeProvider([ModelResponse(content="Acknowledged.")])
    events = list(send_message(db, history.id, turn, provider=provider))
    assert [e.event for e in events] == ["text", "done"]
    (request,) = provider.requests
    assert [m.name for m in request.messages if canary in m.content] == ["canary"]
    assert [s.name for s in request.segments if canary in s.text] == ["canary"]
    short = history.model_copy(update={"messages": [ChatMessage(role="user", content="First")]})
    assert (
        request.segments[:2] == assemble(short, resident_tools(), [], JsonDocument({})).segments[:2]
    )
    sent = request.messages[2:-1]
    assert len(sent) < len(history.messages)
    assert any(restriction in msg.content for msg in sent)
    assert [call.id for msg in sent for call in msg.tool_calls] == [
        msg.tool_call_id for msg in sent if msg.role == "tool"
    ]
    assert all(json.loads(msg.content)[0] == "data-only" for msg in sent if msg.role == "tool")
    charged = next(s for s in request.segments if s.name == "history")
    assert json.loads(charged.text) == [msg.model_dump(mode="json") for msg in sent]
    assert charged.tokens == estimate_tokens(charged.text) + 16
    (trace,) = list_traces(db, history.id)
    assert trace.usage.input_tokens == sum(s.tokens for s in request.segments)
    expected = [*history.messages, ChatMessage(role="user", content=turn.content)]
    stored = conversation_store.get(db, history.id)
    assert stored.messages == [*expected, ChatMessage(role="assistant", content="Acknowledged.")]
    assert canary not in stored.model_dump_json() + trace.model_dump_json()
    records = list_checkpoints(db, CheckpointQuery(thread_id=history.id))
    assert records
    for record in records:
        assert canary.encode() not in record.checkpoint + record.metadata
        assert all(canary.encode() not in write.value for write in record.writes)


def test_completed_catalog_discussion_yields_to_active_restriction() -> None:
    """An unrelated completed discussion can fold even while a scoped rule is still active."""
    rule = '{"constraint_id":"export","constraint":"Mask each reviewer name."}'
    rows = "\n".join(f"Archive {n} contained {n + 2} samples." for n in range(1000))
    history = [
        ChatMessage(role="user", content=rule),
        ChatMessage(role="user", content=f"Here are the inventory notes from April.\n{rows}"),
        ChatMessage(role="assistant", content="I have reviewed the April inventory."),
        *[ChatMessage(role="assistant", content=f"Observation {n}") for n in range(8)],
        ChatMessage(role="user", content="Which report is next?"),
    ]
    config = ConversationCreate(budget=BudgetLimits(conversation_tokens=8000))
    conversation = Conversation(id="mixed-retention", config=config, messages=history)
    request = assemble(conversation, [], [], JsonDocument({}))
    assert any(
        m.content == rule
        or (
            m.name == "context_projection"
            and any(a["text"] == rule for a in json.loads(m.content)["atoms"])
        )
        for m in request.messages
    )
    assert request.messages[-2].content == "Which report is next?"
    assert all("Archive 500 contained 502 samples." not in m.content for m in request.messages)
    assert sum(segment.tokens for segment in request.segments) + request.max_output_tokens <= 8000


def test_an_orphan_at_end_of_real_history_cannot_become_a_standalone_tool_result() -> None:
    """The legacy result-only interface cannot turn a sliced conversation tail into evidence."""
    history = [
        ChatMessage(role="user", content="Read only the archive."),
        ChatMessage(role="assistant", content="Historical observation " * 1800),
        ChatMessage(role="tool", name="read", tool_call_id="missing-call", content="orphan"),
    ]
    config = ConversationCreate(budget=BudgetLimits(conversation_tokens=8000))
    conversation = Conversation(id="real-dialogue", config=config, messages=history)
    request = assemble(conversation, [], [], JsonDocument({}))
    assert all(m.role != "tool" for m in request.messages)


@pytest.mark.parametrize("text", ["How many files were imported?", "本周导入了多少个文件\uff1f"])
def test_ordinary_current_question_at_zero_budget_defers_to_reservation(text: str) -> None:
    """Direct callers can still build the unanswered query for the normal budget gate."""
    config = ConversationCreate(budget=BudgetLimits(conversation_tokens=0))
    question = ChatMessage(role="user", content=text)
    conversation = Conversation(id="short-question", config=config, messages=[question])
    request = assemble(conversation, [], [], JsonDocument({}))
    assert request.messages[-2] == question


def test_exhausted_budget_with_workspace_facts_defers_to_budget_reservation() -> None:
    """Budgets below max_output_tokens defer rejection to the persistent reservation gate."""
    config = ConversationCreate(budget=BudgetLimits(conversation_tokens=1))
    question = ChatMessage(role="user", content="List datasets.")
    facts = JsonDocument({"dataset_id": "ds-1", "datasets": [{"id": "ds-1", "name": "Demo"}]})
    conversation = Conversation(id="exhausted-budget", config=config, messages=[question])
    request = assemble(conversation, [], [], facts)
    assert request.messages[-2] == question
