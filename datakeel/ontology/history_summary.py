# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Soft-budget topic and action summaries for ordinary conversational history."""

import json
from collections import Counter
from collections.abc import Sequence

from pydantic import ValidationError

from datakeel.core.agent_models import ChatMessage
from datakeel.core.context_projection_models import (
    ContextProjectionMessage,
    ContextSpacedMessage,
    source_width,
)
from datakeel.core.context_tokens import estimate_tokens
from datakeel.core.envelopes import envelope
from datakeel.ontology.tool_models import ToolOutcome

_TOPIC_CHARS = 120
_TOPIC_COUNT = 4


_TRANSIENT_NAMES = {
    "memory_context",
    "workspace_context",
    "canary",
    "context_projection",
    "history_summary",
}


class HistorySummaryMessage(ContextSpacedMessage):
    """Carry a local, non-authoritative summary across prompt-only compaction passes."""


def summarize_history(messages: Sequence[ChatMessage]) -> HistorySummaryMessage:
    """Retain bounded topics and typed action IDs without copying read payloads into user text."""
    tools: Counter[tuple[str, str]] = Counter()
    plans: set[str] = set()
    runs: set[str] = set()
    for message in messages:
        if message.role != "tool":
            continue
        try:
            result = ToolOutcome.model_validate_json(message.content)
        except ValidationError:
            tools[(message.name or "unknown", "UNKNOWN")] += 1
            continue
        tools[(message.name or result.name, result.status)] += 1
        if result.plan:
            plans.add(result.plan.id)
        if result.run:
            plans.add(result.run.plan_id)
            runs.add(result.run.id)
    width = sum(map(source_width, messages))
    summary = {
        "compacted_messages": width,
        "compacted_turns": sum(m.role == "user" and m.name is None for m in messages),
        "topics": _topics(messages),
        "tools": [
            {"name": name, "count": count, "status": status}
            for (name, status), count in sorted(tools.items())
        ],
        "plan_ids": sorted(plans),
        "run_ids": sorted(runs),
    }
    return HistorySummaryMessage(
        role="user",
        name="history_summary",
        skipped_after=max(0, width - 1),
        content=json.dumps(summary, ensure_ascii=False, separators=(",", ":")),
    )


def _topics(messages: Sequence[ChatMessage]) -> list[str]:
    topics: list[str] = []
    for message in reversed(messages):
        if message.role != "user" or message.name is not None:
            continue
        topic = " ".join(message.content.split())
        if len(topic) > _TOPIC_CHARS:
            topic = topic[: _TOPIC_CHARS - 3].rstrip() + "..."
        if topic and topic not in topics:
            topics.append(topic)
        if len(topics) == _TOPIC_COUNT:
            break
    return list(reversed(topics))


def history_boundary(messages: Sequence[ChatMessage], keep_recent: int) -> tuple[int, int]:
    """Keep the system prefix, current images, and complete exchanges around the tail cutoff."""
    prefix = 0
    while prefix < len(messages) and messages[prefix].role == "system":
        prefix += 1
    split = max(prefix, len(messages) - max(0, keep_recent))
    split = next(
        (i for i in range(prefix, split) if messages[i].images or messages[i].role == "system"),
        split,
    )
    responses = {
        message.tool_call_id: index
        for index, message in enumerate(messages)
        if message.role == "tool" and message.tool_call_id is not None
    }
    # Walk backward so expanding across one exchange also protects any earlier crossing one.
    for index in range(split - 1, prefix - 1, -1):
        message = messages[index]
        if message.role == "assistant" and any(
            responses.get(call.id, -1) >= split for call in message.tool_calls
        ):
            split = index
    return prefix, split


def render_history(history: Sequence[ChatMessage]) -> str:
    """Serialize exactly the messages attributed to the history segment, after enveloping."""
    return (
        json.dumps([m.model_dump(mode="json") for m in history], separators=(",", ":"))
        if history
        else ""
    )


def soft_history_tokens(messages: Sequence[ChatMessage]) -> int:
    """Preserve the inclusive pre-envelope threshold used to trigger ordinary history folding."""
    return estimate_tokens(render_history(messages))


def rendered_history_tokens(messages: Sequence[ChatMessage]) -> int:
    """Count the exact enveloped JSON text and authorized image allowance."""
    if not messages:
        return 0
    return estimate_tokens(render_history([envelope(m) for m in messages])) + sum(
        image.tokens for m in messages for image in m.images
    )


def visible_message(message: ChatMessage) -> bool:
    """Accept real history and locally derived carriers, excluding replayed prompt-only text."""
    return (
        isinstance(message, (ContextProjectionMessage, HistorySummaryMessage))
        or message.name not in _TRANSIENT_NAMES
    )


def select_history(messages: Sequence[ChatMessage], kept: list[int]) -> list[ChatMessage]:
    """Preserve original ordinals when dropping observations between retained spans."""
    result: list[ChatMessage] = []
    start = 0
    for index in kept:
        message = messages[index]
        before = sum(map(source_width, messages[start:index]))
        after = sum(map(source_width, messages[index + 1 :])) if index == kept[-1] else 0
        if before or after:
            if isinstance(message, ContextProjectionMessage):
                width = source_width(message) + before + after
                message = message.projection.model_copy(update={"source_count": width}).message()
            else:
                raw = (
                    message
                    if isinstance(message, ContextSpacedMessage)
                    else ContextSpacedMessage.model_validate(message, from_attributes=True)
                )
                message = raw.model_copy(
                    update={
                        "skipped_before": raw.skipped_before + before,
                        "skipped_after": raw.skipped_after + after,
                    }
                )
        result.append(message)
        start = index + 1
    return result
