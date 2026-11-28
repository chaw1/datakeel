# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Verify hard-limit packing against original transcript coordinates and live workspace rows."""

import json

import pytest

from datakeel.agent.context import assemble
from datakeel.core.agent_models import (
    ChatMessage,
    Conversation,
    ConversationCreate,
    ToolCall,
    ToolDefinition,
)
from datakeel.core.context_projection_models import ContextProjectionMessage, ContextRetentionError
from datakeel.core.harness_models import BudgetLimits
from datakeel.core.models import JsonDocument
from datakeel.ontology import tool_history
from datakeel.ontology.context_atoms import project_context
from datakeel.ontology.tool_history import compact_history, render_history
from datakeel.ontology.tool_models import ToolOutcome


def test_evicting_observations_between_raw_users_keeps_original_source_ordinals() -> None:
    """Append another question after trimming gaps and compare identities with fresh originals."""
    first = ChatMessage(role="user", content="Never publish.")
    old = ChatMessage(role="assistant", content="可压缩 observation" * 4000)
    repeated = ChatMessage(role="user", content="Review this too.")
    original = [first, old, repeated, old, repeated, old]
    packed = compact_history(original, [], keep_recent_messages=4, max_history_tokens=1400)
    assert isinstance(packed[0], ContextProjectionMessage)
    assert [m.content for m in packed[1:]] == [repeated.content, repeated.content]
    assert all("skipped" not in m.model_dump(mode="json") for m in packed)
    later = [old, ChatMessage(role="user", content="Verify the latest draft.")]
    assert project_context([*packed, *later]) == project_context([*original, *later])


def test_pruning_incomplete_exchange_preserves_following_user_identity() -> None:
    """A partial parallel result cannot be sent, and removing it cannot renumber later spans."""
    calls = [ToolCall(name="read", id=i) for i in ("a", "b")]
    history = [
        ChatMessage(role="user", content="Read metadata only."),
        ChatMessage(role="assistant", tool_calls=calls),
        ChatMessage(role="tool", name="read", tool_call_id="a", content="Unpaired evidence"),
        ChatMessage(role="user", content="Continue."),
    ]
    packed = compact_history(history, [], max_history_tokens=1500)
    assert [m.role for m in packed] == ["user", "user"]
    assert project_context(packed) == project_context(history)


def test_catalog_rows_yield_to_bound_workspace_identity_and_current_question() -> None:
    """When unrelated catalog names consume the budget, retry with only the bound row."""
    bound = {"id": "bound", "name": "Selected"}
    facts = JsonDocument.model_validate(
        {
            "dataset_id": "bound",
            "datasets": [bound, {"id": "other", "name": "unrelated" * 1000}],
            "asset_refs": [{"asset_id": "bound", "version": "r1"}],
            "plans": [],
            "dry_run": True,
        }
    )
    config = ConversationCreate(budget=BudgetLimits(conversation_tokens=4096))
    question = ChatMessage(role="user", content="Review the selected asset.")
    request = assemble(Conversation(id="review", config=config, messages=[question]), [], [], facts)
    assert question in request.messages
    expected = {**facts.root, "datasets": [bound], "datasets_omitted": 1}
    assert json.loads(request.messages[-1].content) == expected
    assert json.loads(next(s.text for s in request.segments if s.name == "workspace")) == expected
    assert sum(s.tokens for s in request.segments) + request.max_output_tokens <= 4096


def test_adaptive_target_keeps_parallel_reads_verbatim_and_discovery_schema_native() -> None:
    """Even the fifth-most-recent reply stays raw inside a protected recent exchange."""
    tool = ToolDefinition(name="read", description="Read metadata", parameters=JsonDocument({}))
    calls = [ToolCall(name="read", id=f"read-{i}") for i in range(5)]
    calls.append(ToolCall(name="tool_search", id="discover"))
    reads = [
        ChatMessage(
            role="tool",
            name=tool.name,
            tool_call_id=call.id,
            content=ToolOutcome(
                name=call.name, status="SUCCEEDED", content=JsonDocument({"text": "r" * 2400})
            ).model_dump_json(),
        )
        for call in calls[:-1]
    ]
    discovery = ChatMessage(
        role="tool",
        name="tool_search",
        tool_call_id="discover",
        content=ToolOutcome(
            name="tool_search",
            status="SUCCEEDED",
            content=JsonDocument({"tools": [tool.model_dump(mode="json")]}),
        ).model_dump_json(),
    )
    assistant = ChatMessage(role="assistant", tool_calls=calls)
    tail = [assistant, *reads, discovery, ChatMessage(role="user", content="Continue.")]
    history = [
        ChatMessage(role="user", content="Only inspect."),
        ChatMessage(role="assistant", content="old" * 10000),
        *tail,
    ]
    packed = compact_history(
        history, [tool], max_history_tokens=4096, available_history_tokens=30000
    )
    assert isinstance(packed[0], ContextProjectionMessage)
    assert packed[1:-2] == [assistant, *reads]
    outcome = ToolOutcome.model_validate_json(packed[-2].content)
    assert outcome.content.root == {"tools": [{"name": "read", "description": "Read metadata"}]}
    assert packed[-1] == tail[-1]


@pytest.mark.parametrize("missing", ["request", "source"])
def test_assembly_refuses_mutated_packing_with_missing_witness(
    monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    """Even a well-formed, internally hashed but incomplete result is stopped before assembly."""

    def corrupt(
        pinned: list[ChatMessage],
        projection: list[ContextProjectionMessage],
        tail: list[ChatMessage],
    ) -> list[ChatMessage]:
        carried = projection[0].projection
        damaged = carried.model_copy(
            update={"atoms": tuple(a for a in carried.atoms if a.kind != missing)}
        )
        return [*pinned, damaged.message(), *tail]

    monkeypatch.setattr(tool_history, "_join", corrupt)
    wording = "private wording to preserve"
    original = [
        ChatMessage(role="user", content=wording),
        ChatMessage(role="assistant", content="generated observation " * 3000),
        *[ChatMessage(role="assistant", content="Later.") for _ in range(8)],
    ]
    facts = JsonDocument.model_validate(
        {"asset_refs": [{"asset_type": "file", "asset_id": "one", "version": "v1"}]}
    )
    with pytest.raises(ContextRetentionError) as stopped:
        assemble(
            Conversation(id="test", config=ConversationCreate(), messages=original), [], [], facts
        )
    assert wording not in str(stopped.value)


def test_interior_system_and_current_question_fit_after_completed_prose_is_removed() -> None:
    """Keep the system instruction across a completed ordinary discussion."""
    restriction = ChatMessage(role="user", content="Never export metadata.")
    policy = ChatMessage(role="system", content="A second system instruction.")
    report = "\n".join(f"Archive {n} contained {n + 1} samples." for n in range(1000))
    current = ChatMessage(role="user", content="Which report is next?")
    history = [
        restriction,
        ChatMessage(role="assistant", content="Previous observation. " * 1500),
        policy,
        ChatMessage(role="user", content=f"Here are the April inventory notes.\n{report}"),
        ChatMessage(role="assistant", content="I reviewed them."),
        current,
    ]
    packed = compact_history(history, [], keep_recent_messages=0, max_history_tokens=1500)
    assert [m.content for m in packed if m.role == "system"] == [policy.content]
    assert packed[-1].content == current.content
    assert "Archive 500 contained" not in render_history(packed)
    assert project_context(packed).atoms[:1] == project_context(history).atoms[:1]


def test_feasible_original_span_is_not_rejected_for_projection_overhead() -> None:
    """At an inclusive raw limit, a single required utterance survives with its position."""
    restriction = ChatMessage(role="user", content="Never export any original file.")
    history = [
        ChatMessage(role="assistant", content="old" * 2000),
        restriction,
        *[ChatMessage(role="assistant", content="observation" * 1000) for _ in range(10)],
    ]
    limit = len(render_history([restriction]).encode())
    packed = compact_history(history, [], max_history_tokens=limit)
    assert render_history(packed) == render_history([restriction])
    assert project_context(packed).atoms == project_context(history).atoms


def test_id_bearing_standalone_result_requires_fixture_mode() -> None:
    """One detached result can exercise direct folding but cannot enter a real assembled prompt."""
    detached = ChatMessage(role="tool", name="inspect", tool_call_id="orphan", content="example")
    assert compact_history([detached], []) == [detached]
    speech = ChatMessage(role="user", content="A question")
    assert all(m.role != "tool" for m in compact_history([speech, detached], []))
    con = Conversation(id="orphans", config=ConversationCreate(), messages=[detached])
    assert all(m.role != "tool" for m in assemble(con, [], [], JsonDocument({})).messages)
