# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Reconstruct model response order across persisted specialist conversations."""

from collections.abc import Iterator, Sequence

from datakeel.agent.models import AgentEvent, ConversationView
from datakeel.agent.service import get_conversation
from datakeel.core.agent_models import ChatMessage, ScriptedResponse
from datakeel.core.models import BoundaryModel
from datakeel.storage import conversation_store
from datakeel.storage.database import Database


class ReplayChild(BoundaryModel):
    """Keep authorized child evidence beside its recorded parent invocation."""

    parent_call_id: str
    agent_name: str
    conversation: ConversationView


def replay_children(db: Database, conversation_id: str, actor: str) -> tuple[ReplayChild, ...]:
    """Read only descendants of an already authorized source, enforcing each session owner."""
    source = conversation_store.get(db, conversation_id)
    family = conversation_store.list_all(db, root_id=source.root_conversation_id or source.id)
    descendants = {source.id}
    selected: list[ReplayChild] = []
    for child in family:
        if child.parent_conversation_id in descendants and child.parent_tool_call_id:
            descendants.add(child.id)
            selected.append(
                ReplayChild(
                    parent_call_id=child.parent_tool_call_id,
                    agent_name=child.agent_name,
                    conversation=get_conversation(db, child.id, actor=actor),
                )
            )
    return tuple(selected)


def message_scripts(
    message: ChatMessage,
    children: Sequence[ReplayChild],
    agent: str | None = None,
) -> Iterator[ScriptedResponse]:
    """Place a child's model responses immediately after the parent's delegation call."""
    yield ScriptedResponse(content=message.content, tool_calls=message.tool_calls, agent=agent)
    by_call = {child.parent_call_id: child for child in children}
    for call in message.tool_calls:
        child = by_call.get(call.id)
        if child is not None:
            for reply in child.conversation.messages:
                if reply.role == "assistant":
                    yield from message_scripts(reply, children, child.agent_name)


def replay_events(
    events: Sequence[AgentEvent],
    children: Sequence[ReplayChild],
) -> list[AgentEvent]:
    """Merge child evidence at its parent call, deduplicating forwarded event identities."""
    by_call = {child.parent_call_id: child for child in children}
    seen: set[str] = set()
    result: list[AgentEvent] = []

    def append(items: Sequence[AgentEvent]) -> None:
        for event in items:
            if event.id in seen:
                continue
            seen.add(event.id)
            result.append(event)
            child = by_call.get(event.call.id) if event.call else None
            if child is not None:
                append(child.conversation.events)

    append(events)
    return result
