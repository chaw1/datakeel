# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Project only public categories, correlation IDs and settled model measurements."""

from __future__ import annotations

import re
from functools import cache
from typing import TYPE_CHECKING

from datakeel.actions.parameters import PARAMETER_TYPES
from datakeel.harness.otel_spans import AttributeValue, SpanRef, TraceSpan, safe_id, unix_ns
from datakeel.ontology.functions import PARAMETER_MODELS
from datakeel.ontology.tooling import CONTROL_TOOLS
from datakeel.routing.config import load_prices

if TYPE_CHECKING:
    from datakeel.core.harness_models import ModelCallTrace

_ERROR_TYPES = {
    "provider_error": "provider_error",
    "extractor_error": "provider_error",
    "transcription_error": "provider_error",
    "parse_failure": "parse_failure",
    "decode_error": "parse_failure",
    "invalid_response": "parse_failure",
    "replay_missing": "recording_error",
    "recording_missing": "recording_error",
    "provider_quota_exhausted": "quota_exceeded",
    "timeout": "timeout",
    "quota": "quota_exceeded",
    "recording_error": "recording_error",
    "error": "unknown",
}
_FINISH_REASONS = {
    "stop",
    "end_turn",
    "stop_sequence",
    "tool_use",
    "tool_calls",
    "function_call",
    "length",
    "truncated",
    "max_tokens",
    "content_filter",
    "refusal",
    "draft",
    "repair",
}
_AGENTS = {
    "main",
    "catalog-analyst",
    "evidence-reviewer",
    "kg-standard-analyst",
    "metric-manager",
    "production-ops",
    "training-auditor",
}
_TOOLS = (
    frozenset(PARAMETER_MODELS)
    | PARAMETER_TYPES.keys()
    | CONTROL_TOOLS
    | {
        "delegate_agent",
        "tool_search",
        "write_memory",
        "search_memories",
        "update_memory",
        "get_plan_status",
        "list_pending_plans",
        "list_workflows",
        "get_workflow_run",
    }
)
_PRICE_VERSION = re.compile(r"(?:unknown:)?[0-9]{4}-[0-9]{2}-[0-9]{2}")


def tool_name(value: str) -> str:
    """Return only tools declared in the built-in read and action registries."""
    return value if value in _TOOLS else "unknown"


def agent_name(value: str) -> str:
    """Expose built-in specialist names from the public contract vocabulary."""
    return value if value in _AGENTS else "unknown"


def agent_path(value: str) -> str:
    """Accept built-in paths with bounded numeric delegation ordinals."""
    if value in {"datasheets", "label_drafts", "intent_planner"}:
        return value
    root, *children = value.split("/")
    if root != "main":
        return "unknown"
    for child in children:
        name, _, ordinal = child.partition("#")
        if name not in _AGENTS or not re.fullmatch(r"[1-9][0-9]{0,8}", ordinal):
            return "unknown"
    return value


@cache
def _known_models() -> frozenset[str]:
    # Priced routes and the public, bundled offline extraction/transcription profiles.
    return frozenset(row.model for row in load_prices().models) | {
        "scripted",
        "scripted-v1",
        "scripted-auto-fixture",
        "scripted-long-v1",
        "scripted-truncation-v1",
        "deepseek-v4-flash",
        "qwen3.5:9b",
        "rapidocr-3.10.0-defaults",
        "RapidOCR 3.10.0 defaults",
    }


def _model_name(value: str) -> str:
    return value if value in _known_models() else safe_id(value)


def _price_version(value: str) -> str:
    if _PRICE_VERSION.fullmatch(value) or value in {"offline", "label-draft-profile", "unknown"}:
        return value
    return safe_id(value)


def model_times(item: ModelCallTrace) -> tuple[int, int]:
    """Estimate the call start from its settlement timestamp and recorded latency."""
    end = unix_ns(item.created_at)
    return max(0, end - round(item.latency_ms * 1_000_000)), end


def _model_attributes(item: ModelCallTrace, model: str) -> dict[str, AttributeValue]:
    session = safe_id(item.conversation_id)
    attributes: dict[str, AttributeValue] = {
        "datakeel.trace.id": safe_id(item.id),
        "datakeel.reservation.id": safe_id(item.reservation_id),
        "datakeel.call_type": item.call_type,
        "datakeel.turn": item.turn,
        "datakeel.agent_path": agent_path(item.agent_path),
        "datakeel.depth": item.depth,
        "datakeel.tool_calls": item.tool_calls,
        "datakeel.cost_usd": float(item.cost_usd),
        "datakeel.cost_nanos": int(item.cost_usd.scaleb(9)),
        "datakeel.price_version": _price_version(item.price_version),
        "datakeel.budget_exceeded": item.budget_exceeded,
        "datakeel.billing_status": item.billing_status,
        "datakeel.accounted_tokens": item.accounted_tokens,
        "datakeel.accounting_conversation_id": safe_id(
            item.accounting_conversation_id or item.conversation_id
        ),
        "datakeel.timing": "estimated_from_settlement",
        "gen_ai.operation.name": "chat",
        "gen_ai.provider.name": item.provider
        if item.provider in {"fake", "openai", "anthropic", "ollama", "replay", "gliner2"}
        else "unknown",
        "gen_ai.request.model": model,
        "openinference.span.kind": "LLM",
        "llm.model_name": model,
    }
    if item.parent_tool_call_id is not None:
        attributes["datakeel.parent_tool_call_id"] = safe_id(item.parent_tool_call_id)
    if item.call_type in {"conversation", "intent_classifier"}:
        attributes["gen_ai.conversation.id"] = session
        attributes["session.id"] = session
    else:
        key = "datakeel.plan.id" if item.agent_path == "label_drafts" else "datakeel.run.id"
        attributes[key] = session
    return attributes


def _usage_attributes(item: ModelCallTrace) -> dict[str, AttributeValue]:
    if item.billing_status == "unknown" and item.observed_usage is None:
        return {}
    usage = item.observed_usage or item.usage
    return {
        "gen_ai.usage.input_tokens": usage.input_tokens,
        "gen_ai.usage.output_tokens": usage.output_tokens,
        "llm.token_count.prompt": usage.input_tokens,
        "llm.token_count.completion": usage.output_tokens,
        "gen_ai.usage.cache_read.input_tokens": usage.cache_read_tokens,
        "llm.token_count.prompt_details.cache_read": usage.cache_read_tokens,
        "gen_ai.usage.cache_write.input_tokens": usage.cache_write_tokens,
    }


def _finish_reason(value: str) -> tuple[str, str | None]:
    if value == "服务商额度不足":
        return "quota", "quota_exceeded"
    if re.fullmatch(r"http_[45][0-9]{2}", value):
        return value, "provider_error"
    error = _ERROR_TYPES.get(value)
    return (value if error or value in _FINISH_REASONS else "unknown"), error


def model_span(
    item: ModelCallTrace,
    parent: SpanRef,
    *,
    links: tuple[SpanRef, ...] = (),
    unknown_parent: bool = False,
) -> TraceSpan:
    """Encode a settled model call once, retaining unknown billing and observed subsets."""
    model = _model_name(item.model)
    attributes = _model_attributes(item, model) | _usage_attributes(item)
    reason, error = _finish_reason(item.stop_reason)
    attributes["datakeel.stop_reason"] = reason
    if item.stop_reason:
        attributes["gen_ai.response.finish_reasons"] = ("error" if error else reason,)
    if error:
        attributes["error.type"] = error
    if unknown_parent:
        attributes["datakeel.unknown_parent"] = True
    start, end = model_times(item)
    return TraceSpan(
        ref=SpanRef(group=parent.group, kind="model", id=item.id),
        name=f"chat {model}",
        start=start,
        end=end,
        parent=parent,
        links=links,
        attributes=attributes,
        error=error,
    )
