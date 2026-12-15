# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Keep discovery schemas and large read history compact only at the prompt boundary."""

import json
from collections.abc import Sequence
from typing import TypedDict, Unpack

from pydantic import JsonValue, ValidationError

from datakeel.core.agent_models import ChatMessage, ToolDefinition
from datakeel.core.context_projection_models import (
    ContextCapacityError,
    ContextProjectionMessage,
    source_width,
)
from datakeel.core.models import JsonDocument
from datakeel.ontology.context_atoms import project_context, requires_retention, verify_retention
from datakeel.ontology.history_minimum import PackingSources, minimum_originals, raw_tails
from datakeel.ontology.history_summary import (
    history_boundary,
    render_history,
    rendered_history_tokens,
    select_history,
    soft_history_tokens,
    summarize_history,
    visible_message,
)
from datakeel.ontology.tool_models import ToolOutcome

__all__ = ["DEFERRED_READ_FUNCTIONS", "compact_history", "compact_tool_search", "render_history"]

_PREVIEW_DEPTH = 2
DEFERRED_READ_FUNCTIONS = frozenset(
    {
        "ask_data",
        "list_metrics",
        "explain_metric",
        "impact_of",
        "query_kg",
        "explain_relation",
        "query_standard_coverage",
        "list_standard_usage",
        "list_quality_rules",
        "get_table_quality",
        "annotation_quality",
        "annotation_precedents",
        "training_distribution",
        "training_leakage",
        "get_training_quality",
        "inspect_image_samples",
        "inspect_image_crops",
        "project_progress",
        "package_status",
        "annotator_workload",
        "rework_rate",
        "annotation_consistency",
        "prelabel_confidence",
        "label_set_diff",
        "next_task",
        "production_objects",
        "production_prelabel_accuracy",
        "production_precedents",
        "lease_status",
        "skill_workload",
        "package_acceptance",
        "assignees",
    }
)


def compact_tool_search(
    message: ChatMessage, loaded_tools: Sequence[ToolDefinition]
) -> ChatMessage:
    """Drop parameter schemas that the request already declares as native tool definitions."""
    if message.role != "tool" or message.name != "tool_search":
        return message
    try:
        outcome = ToolOutcome.model_validate_json(message.content)
    except ValidationError:
        return message
    definitions = outcome.content.root.get("tools")
    if not isinstance(definitions, list):
        return message
    loaded = [json.dumps(tool.model_dump(mode="json"), sort_keys=True) for tool in loaded_tools]
    content: dict[str, JsonValue] = {
        **{
            key: value
            for key, value in outcome.content.root.items()
            if outcome.content.root.get("truncated") is True
            or key not in {"total_matches", "truncated"}
        },
        "tools": [
            {key: value for key, value in item.items() if key != "parameters"}
            if isinstance(item, dict) and json.dumps(item, sort_keys=True) in loaded
            else item
            for item in definitions
        ],
    }
    outcome = outcome.model_copy(update={"content": JsonDocument(content)})
    return message.model_copy(update={"content": outcome.model_dump_json()})


class _FoldOptions(TypedDict, total=False):
    keep_recent_tools: int
    max_tool_bytes: int
    keep_recent_messages: int
    detached_results_with_ids: bool


def compact_history(
    messages: Sequence[ChatMessage],
    loaded_tools: Sequence[ToolDefinition],
    *,
    max_history_tokens: int | None = None,
    available_history_tokens: int | None = None,
    facts: JsonDocument | None = None,
    root_user: bool = True,
    **folding: Unpack[_FoldOptions],
) -> list[ChatMessage]:
    """Build transient history from originals, charging the final enveloped representation.

    max_history_tokens triggers adaptive compaction. An assembler can supply the actual
    remaining allowance separately, so a feasible required span may exceed that target.
    """
    sources = PackingSources(facts=facts, root_user=root_user)
    current = _current_sources(messages, sources)
    compacted = _initial_fold(current, loaded_tools, folding)
    prepare = list[ChatMessage] if _detached(current, max_history_tokens, folding) else _paired
    if max_history_tokens is None:
        return prepare([m for m in compacted if visible_message(m)])
    required = requires_retention(current, facts, root_user=root_user)
    capacity = (
        max_history_tokens
        if not required or available_history_tokens is None
        else available_history_tokens
    )
    charge = rendered_history_tokens if required else soft_history_tokens
    target = min(max_history_tokens, capacity)
    complete = prepare(compacted)
    if charge(complete) <= target:
        return complete
    prefix, split = history_boundary(current, folding.get("keep_recent_messages", 8))
    compacted[split:] = [compact_tool_search(m, loaded_tools) for m in current[split:]]
    compacted[prefix:split] = [
        _fold_read(m, 256) if m.role == "tool" else m for m in compacted[prefix:split]
    ]
    complete = prepare(compacted)
    if not required:
        if prefix == split or charge(complete) <= target:
            return complete
        summary = summarize_history(current[prefix:split])
        return prepare([*compacted[:prefix], summary, *compacted[split:]])
    if charge(complete) > target:
        boundary = (prefix, split)
        try:
            packed = _pack(current, compacted, boundary, capacity, sources)
        except ContextCapacityError:
            if rendered_history_tokens(complete) > capacity:
                sources = sources.model_copy(update={"required_only": True})
                complete = _pack(current, compacted, boundary, capacity, sources)
        else:
            complete = packed
    verify_retention(
        messages, complete, facts, root_user=root_user, required_only=sources.required_only
    )
    return complete


def _detached(messages: Sequence[ChatMessage], limit: int | None, folding: _FoldOptions) -> bool:
    """Recognize standalone results before slicing any conversation into smaller windows."""
    if all(m.role == "tool" for m in messages):
        return folding.get("detached_results_with_ids", True) or all(
            m.tool_call_id is None for m in messages
        )
    # Explicit read-folding callers can provide pre-protocol records mixed with text.
    return (
        limit is None
        and bool({"keep_recent_tools", "max_tool_bytes"} & folding.keys())
        and not any(m.tool_calls for m in messages)
        and any(m.role == "tool" and m.tool_call_id is None for m in messages)
    )


def _current_sources(messages: Sequence[ChatMessage], sources: PackingSources) -> list[ChatMessage]:
    return [
        project_context(
            [m], sources.facts, root_user=sources.root_user, subsequent=messages[i + 1 :]
        ).message()
        if isinstance(m, ContextProjectionMessage)
        else _hide_memory_write(m)
        for i, m in enumerate(messages)
    ]


def _initial_fold(
    current: list[ChatMessage], loaded_tools: Sequence[ToolDefinition], folding: _FoldOptions
) -> list[ChatMessage]:
    compacted = [compact_tool_search(message, loaded_tools) for message in current]
    candidates = [
        i for i, m in enumerate(compacted) if m.role == "tool" and m.name != "tool_search"
    ]
    keep_recent_tools = folding.get("keep_recent_tools", 4)
    older = candidates[:-keep_recent_tools] if keep_recent_tools > 0 else candidates
    for i in older:
        compacted[i] = _fold_read(compacted[i], folding.get("max_tool_bytes", 2048))
    return compacted


def _hide_memory_write(message: ChatMessage) -> ChatMessage:
    """Explicit writes carry the memory body in historical assistant arguments."""
    if not any(
        call.name == "write_memory" and "content" in call.arguments.root
        for call in message.tool_calls
    ):
        return message
    calls = [
        call.model_copy(
            update={
                "arguments": JsonDocument(
                    {k: v for k, v in call.arguments.root.items() if k != "content"}
                )
            }
        )
        if call.name == "write_memory"
        else call
        for call in message.tool_calls
    ]
    return message.model_copy(update={"tool_calls": calls})


def _paired(messages: Sequence[ChatMessage]) -> list[ChatMessage]:
    """Pass only complete, contiguous native call/response groups to the provider."""
    kept: list[int] = []
    i = 0
    while i < len(messages):
        message = messages[i]
        i += 1
        if not visible_message(message) or message.role == "tool":
            continue
        if not message.tool_calls:
            kept.append(i - 1)
            continue
        end = i
        while end < len(messages) and messages[end].role == "tool":
            end += 1
        replies = messages[i:end]
        ids = [call.id for call in message.tool_calls]
        if len(set(ids)) == len(ids) == len(replies) and set(ids) == {
            r.tool_call_id for r in replies
        }:
            kept.extend(range(i - 1, end))
        i = end
    return select_history(messages, kept)


def _join(
    pinned: list[ChatMessage], projection: list[ContextProjectionMessage], tail: list[ChatMessage]
) -> list[ChatMessage]:
    history = [*pinned, *projection, *tail]
    if projection and not projection[0].projection.atoms:
        # No witness must be rendered. Attach the omitted width to the adjoining message.
        return select_history(history, [i for i in range(len(history)) if i != len(pinned)])
    return history


def _pack(
    current: list[ChatMessage],
    folded: list[ChatMessage],
    boundary: tuple[int, int],
    capacity: int,
    sources: PackingSources,
) -> list[ChatMessage]:
    # Keep the freshest complete suffix. Move its oldest exchange into the projection only
    # if folding observations still cannot fund the protected suffix at the hard limit.
    prefix, split = boundary
    pinned = _paired(current[:prefix])
    offset = sum(map(source_width, current[:prefix]))
    remainder = list(current[prefix:split])
    while True:
        tail = folded[split:]
        required = project_context(
            remainder,
            sources.facts,
            offset=offset,
            root_user=sources.root_user,
            subsequent=tail,
            required_only=sources.required_only,
        )
        projection = [required.message()] if remainder else []
        history = _join(pinned, projection, _paired(tail))
        if rendered_history_tokens(history) <= capacity:
            return history
        lean = [_fold_read(m, 256) if m.role == "tool" else m for m in tail]
        history = _join(pinned, projection, _paired(lean))
        cost = rendered_history_tokens(history)
        if cost <= capacity:
            return history
        if tail and tail[0].role in {"system", "user"}:
            for retained in raw_tails(tail, sources, offset + required.source_count):
                minimum = _join(pinned, projection, retained)
                cost = rendered_history_tokens(minimum)
                if cost <= capacity:
                    return minimum
        if not tail or tail[0].images or tail[0].role == "system":
            if sources.required_only:
                return minimum_originals(current, sources, capacity, cost)
            raise ContextCapacityError(cost, capacity)
        end = split + 1
        while end < len(current) and current[end].role == "tool":
            end += 1
        remainder = (
            current[prefix:end] if sources.required_only else [*projection, *current[split:end]]
        )
        split = end


def _fold_read(message: ChatMessage, max_tool_bytes: int) -> ChatMessage:
    original_bytes = len(message.content.encode("utf-8"))
    if original_bytes <= max_tool_bytes:
        return message
    try:
        outcome = ToolOutcome.model_validate_json(message.content)
    except ValidationError:
        return message
    if (
        outcome.plan is not None
        or outcome.run is not None
        or outcome.content.root.get("folded") is True
    ):
        return message
    summary: dict[str, JsonValue] = {
        "folded": True,
        "original_bytes": original_bytes,
        "keys": list(outcome.content.root),
        "fields": {key: _preview(value) for key, value in outcome.content.root.items()},
    }
    folded = outcome.model_copy(update={"content": JsonDocument(summary)})
    return message.model_copy(update={"content": folded.model_dump_json()})


def _preview(value: JsonValue, depth: int = 0) -> JsonValue:
    if isinstance(value, str):
        return value[:240]
    if isinstance(value, list):
        return {
            "item_count": len(value),
            "preview": [_preview(item, depth + 1) for item in value[:2]]
            if depth < _PREVIEW_DEPTH
            else [],
        }
    if isinstance(value, dict):
        return {
            "keys": list(value),
            "item_count": len(value),
            "preview": {key: _preview(value[key], depth + 1) for key in list(value)[:2]}
            if depth < _PREVIEW_DEPTH
            else {},
        }
    return value
