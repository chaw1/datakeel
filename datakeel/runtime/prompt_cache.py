# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Apply bounded Anthropic breakpoints and stable OpenAI request prefixes."""

from langchain_core.messages import BaseMessage, SystemMessage
from pydantic import JsonValue

from datakeel.core.agent_models import ModelRequest
from datakeel.http.provider_transport import canonical_tools


def cached_system(messages: list[BaseMessage], request: ModelRequest) -> list[BaseMessage]:
    """Mark the end of stable system instructions, never canary or workspace text."""
    volatile = {segment.text for segment in request.segments if segment.kind == "volatile"}
    stable = [
        i
        for i, m in enumerate(messages)
        if isinstance(m, SystemMessage)
        and isinstance(m.content, str)
        and m.content
        and m.content not in volatile
        and m.name != "canary"
    ]
    if stable:
        index = stable[-1]
        message = messages[index]
        block: dict[str, object] = {
            "type": "text",
            "text": message.content,
            "cache_control": {"type": "ephemeral"},
        }
        messages[index] = message.model_copy(update={"content": [block]})
    return messages


def native_tools(request: ModelRequest, *, anthropic_cache: bool) -> list[dict[str, JsonValue]]:
    """Use the installed Anthropic binder's native format to retain cache_control."""
    definitions = canonical_tools(request)
    tools: list[dict[str, JsonValue]] = [
        {
            "name": tool.root["name"],
            "description": tool.root["description"],
            "input_schema": tool.root["parameters"],
        }
        if anthropic_cache
        else {"type": "function", "function": tool.root}
        for tool in definitions
    ]
    if anthropic_cache and tools:
        tools[-1]["cache_control"] = {"type": "ephemeral"}
    return tools
