# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Pack the ephemeral prompt and reserve the exact rendered history segment."""

import json

from datakeel.core.agent_models import (
    ChatMessage,
    ContextSegment,
    Conversation,
    ModelRequest,
    ToolDefinition,
)
from datakeel.core.context_projection_models import ContextCapacityError
from datakeel.core.context_tokens import estimate_tokens
from datakeel.core.envelopes import envelope
from datakeel.core.models import JsonDocument
from datakeel.ontology.context_atoms import requires_retention
from datakeel.ontology.tool_history import compact_history, render_history


def render_prompt(
    conversation: Conversation,
    core_tools: list[ToolDefinition],
    loaded_tools: list[ToolDefinition],
    facts: JsonDocument,
    prefix: list[ChatMessage],
) -> ModelRequest:
    """Build each attempt against current facts, trimming rediscoverable catalog rows on demand."""
    prefix_text = {message.name: message.content for message in prefix}
    parts = [
        ("instructions", "stable", prefix_text[None]),
        ("core_tools", "stable", _schemas(core_tools)),
        ("canary", "volatile", prefix_text.get("canary", "")),
        ("discovered_tools", "volatile", _schemas(loaded_tools) if loaded_tools else ""),
        ("memory", "volatile", prefix_text.get("memory_context", "")),
    ]
    segments = [
        ContextSegment.model_validate(
            {"name": name, "kind": kind, "text": content, "tokens": estimate_tokens(content) + 16}
        )
        for name, kind, content in parts
        if content
    ]
    try:
        history, volatile = _volatile(conversation, loaded_tools, facts, segments)
    except ContextCapacityError:
        datasets = facts.root.get("datasets")
        if not isinstance(datasets, list):
            raise
        selected = [
            row
            for row in datasets
            if isinstance(row, dict) and row.get("id") == facts.root.get("dataset_id")
        ]
        if len(selected) == len(datasets):
            raise
        facts = JsonDocument.model_validate(
            {**facts.root, "datasets": selected, "datasets_omitted": len(datasets) - len(selected)}
        )
        history, volatile = _volatile(conversation, loaded_tools, facts, segments)
    return ModelRequest(
        model=conversation.config.model,
        messages=[
            *prefix,
            *history,
            ChatMessage(role="user", content=facts.model_dump_json(), name="workspace_context"),
        ],
        tools=[*core_tools, *loaded_tools],
        segments=[*segments, *volatile],
        max_output_tokens=conversation.config.max_output_tokens,
    )


def _volatile(
    conversation: Conversation,
    loaded_tools: list[ToolDefinition],
    facts: JsonDocument,
    prefix: list[ContextSegment],
) -> tuple[list[ChatMessage], list[ContextSegment]]:
    budget = conversation.config.budget
    workspace = [_segment("workspace", facts.model_dump_json())] if facts.root else []
    fixed = sum(segment.tokens for segment in [*prefix, *workspace])
    available = (
        min(budget.conversation_tokens, budget.daily_tokens) - conversation.config.max_output_tokens
    )
    root_user = conversation.parent_conversation_id is None
    if fixed > available:
        catalog = facts.root.get("datasets")
        trim_catalog = (
            available > 0
            and isinstance(catalog, list)
            and any(
                not isinstance(row, dict) or row.get("id") != facts.root.get("dataset_id")
                for row in catalog
            )
        )
        if trim_catalog or requires_retention(conversation.messages, facts, root_user=root_user):
            raise ContextCapacityError(fixed, max(0, available))
    raw = compact_history(
        conversation.messages,
        loaded_tools,
        facts=facts,
        root_user=root_user,
        detached_results_with_ids=False,
        max_history_tokens=max(4096, budget.conversation_tokens // 2),
        available_history_tokens=max(0, available - fixed - 16),
    )
    history = [envelope(message) for message in raw]
    segments = [_segment("history", render_history(history))] if history else []
    segments.extend(workspace)
    visual_tokens = sum(image.tokens for message in history for image in message.images)
    if visual_tokens:
        segments.append(
            ContextSegment(name="vision", kind="volatile", text="", tokens=visual_tokens)
        )
    return history, segments


def _segment(name: str, text: str) -> ContextSegment:
    return ContextSegment(name=name, kind="volatile", text=text, tokens=estimate_tokens(text) + 16)


def _schemas(tools: list[ToolDefinition]) -> str:
    return json.dumps(
        [tool.model_dump(mode="json") for tool in tools], sort_keys=True, separators=(",", ":")
    )
