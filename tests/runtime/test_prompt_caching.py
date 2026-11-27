# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Inspect installed SDK wire payloads without contacting any model endpoint."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Literal

import httpx
import pytest
from langchain_core.messages import AIMessage
from langchain_core.messages.ai import InputTokenDetails, UsageMetadata

from datakeel.core.agent_models import (
    ChatMessage,
    ContextSegment,
    ConversationCreate,
    ModelRequest,
    ToolDefinition,
)
from datakeel.core.harness_models import TokenUsage
from datakeel.core.models import JsonDocument
from datakeel.core.provider_settings import ProviderSettings as Settings
from datakeel.runtime.chat import _response
from datakeel.runtime.chat_provider import model_provider

if TYPE_CHECKING:
    from pydantic import JsonValue


def request_fixture() -> ModelRequest:
    """Mix stable systems and volatile context with intentionally unsorted tool schemas."""
    return ModelRequest(
        model="fixture-model",
        agent_name="inspector",
        segments=[
            ContextSegment(name="workspace", kind="volatile", text="changing facts", tokens=3),
            ContextSegment(name="system", kind="stable", text="Stable guidance", tokens=3),
        ],
        messages=[
            ChatMessage(role="system", content="changing facts"),
            ChatMessage(role="system", content="Stable guidance"),
            ChatMessage(role="system", content="sentinel", name="canary"),
            ChatMessage(role="user", content="Inspect data"),
        ],
        tools=[
            ToolDefinition(
                name=name,
                description="Fixture tool",
                parameters=JsonDocument(
                    {
                        "type": "object",
                        "properties": {"z": {"type": "string"}, "a": {"type": "number"}},
                    }
                ),
            )
            for name in ["z_tool", "a_tool"]
        ],
    )


def capture_body(
    request: ModelRequest,
    kind: Literal["openai", "anthropic"],
    settings: Settings,
) -> dict[str, JsonValue]:
    """Capture a non-streaming actual SDK request and return valid fixture usage."""
    bodies: list[dict[str, JsonValue]] = []

    def respond(wire: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(wire.content))
        payload: dict[str, JsonValue] = (
            {
                "choices": [{"message": {"role": "assistant", "content": "Done"}}],
                "usage": {
                    "prompt_tokens": 20,
                    "completion_tokens": 2,
                    "prompt_tokens_details": {"cached_tokens": 8},
                },
            }
            if kind == "openai"
            else {
                "id": "msg-fixture",
                "type": "message",
                "role": "assistant",
                "model": request.model,
                "content": [{"type": "text", "text": "Done"}],
                "stop_reason": "end_turn",
                "usage": {
                    "input_tokens": 20,
                    "output_tokens": 2,
                    "cache_read_input_tokens": 8,
                    "cache_creation_input_tokens": 4,
                },
            }
        )
        return httpx.Response(200, json=payload)

    with (
        httpx.Client(transport=httpx.MockTransport(respond), trust_env=False) as client,
        model_provider(
            ConversationCreate(provider=kind),
            settings,
            client,
            {"reasoning_effort": "low"} if kind == "openai" else None,
        ) as provider,
    ):
        result = provider.complete(request)
        assert result.usage.cache_read_tokens == 8
        assert result.usage.cache_write_tokens == (4 if kind == "anthropic" else 0)
    return bodies[0]


@pytest.mark.parametrize("enabled", [True, False])
def test_anthropic_when_caching_enabled_marks_only_stable_system_and_last_tool(
    *,
    enabled: bool,
) -> None:
    """Native Anthropic declarations preserve cache_control through bind_tools conversion."""
    body = capture_body(
        request_fixture(),
        "anthropic",
        Settings.model_validate(
            {
                "anthropic_api_key": "fixture-key",
                "anthropic_base_url": "https://fixture.invalid",
                "prompt_caching": enabled,
            }
        ),
    )
    serialized = json.dumps(body)
    assert serialized.count('"cache_control"') == (2 if enabled else 0)
    assert serialized.count('"cache_control"') <= 4
    if enabled:
        systems = body["system"]
        tools = body["tools"]
        assert isinstance(systems, list)
        assert isinstance(tools, list)
        assert systems[0] == {
            "type": "text",
            "text": "Stable guidance",
            "cache_control": {"type": "ephemeral"},
        }
        assert isinstance(tools[-1], dict)
        assert tools[-1]["cache_control"] == {"type": "ephemeral"}
        assert all("cache_control" not in str(item) for item in systems[1:])


@pytest.mark.parametrize(
    ("endpoint", "opt_in", "enabled", "expected"),
    [
        ("https://fixture.invalid/v1", False, True, False),
        ("https://fixture.invalid/v1", True, True, True),
        ("https://api.openai.com/v1", False, True, True),
        ("https://api.openai.com.evil.invalid/v1", False, True, False),
        ("http://api.openai.com/v1", False, True, False),
        ("https://api.openai.com/v1", True, False, False),
    ],
)
def test_openai_when_cache_key_allowed_preserves_gateway_and_reasoning_options(
    endpoint: str,
    *,
    opt_in: bool,
    enabled: bool,
    expected: bool,
) -> None:
    """Unknown cache key fields are opt-in on compatible gateways and absent when disabled."""
    body = capture_body(
        request_fixture(),
        "openai",
        Settings.model_validate(
            {
                "openai_api_key": "fixture-key",
                "openai_base_url": endpoint,
                "openai_prompt_cache_key": opt_in,
                "prompt_caching": enabled,
            }
        ),
    )
    assert ("prompt_cache_key" in body) == expected
    assert body["reasoning_effort"] == "low"
    assert '"cache_control"' not in json.dumps(body)
    messages = body["messages"]
    assert isinstance(messages, list)
    assert isinstance(messages[0], dict)
    assert messages[0]["content"] == "Stable guidance"


def test_openai_when_tools_reordered_has_identical_prefix_and_key() -> None:
    """Volatile user text and tool dictionary insertion order cannot perturb the stable key."""
    request = request_fixture()
    settings = Settings.model_validate({"openai_api_key": "fixture-key"})
    before = capture_body(request, "openai", settings)
    tools = [
        t.model_copy(
            update={
                "parameters": JsonDocument(
                    {
                        "properties": {"a": {"type": "number"}, "z": {"type": "string"}},
                        "type": "object",
                    }
                )
            }
        )
        for t in reversed(request.tools)
    ]
    after = capture_body(
        request.model_copy(
            update={
                "tools": tools,
                "messages": [
                    *request.messages[:-1],
                    ChatMessage(role="user", content="Different volatile question"),
                ],
            }
        ),
        "openai",
        settings,
    )
    assert before["tools"] == after["tools"]
    assert before["prompt_cache_key"] == after["prompt_cache_key"]
    assert list(json.loads(json.dumps(before))["tools"][0]["function"]["parameters"]) == [
        "properties",
        "type",
    ]
    other = capture_body(
        request.model_copy(update={"agent_name": "another-agent"}), "openai", settings
    )
    assert before["prompt_cache_key"] != other["prompt_cache_key"]


@pytest.mark.parametrize("creation", [0, 13])
def test_usage_when_cache_details_present_extracts_both_provider_categories(creation: int) -> None:
    """Cache reads/writes remain subsets of authoritative input usage without double counting."""
    response = _response(
        AIMessage(
            content="Done",
            usage_metadata=UsageMetadata(
                input_tokens=100,
                output_tokens=3,
                total_tokens=103,
                input_token_details=InputTokenDetails(cache_read=20, cache_creation=creation),
            ),
        )
    )
    assert response.usage == TokenUsage(
        input_tokens=100, output_tokens=3, cache_read_tokens=20, cache_write_tokens=creation
    )


def test_anthropic_when_no_stable_system_or_tools_has_no_breakpoints() -> None:
    """Empty and volatile-only prompts do not acquire an artificial cache prefix."""
    request = request_fixture().model_copy(
        update={
            "tools": [],
            "messages": [
                ChatMessage(role="system", content=""),
                ChatMessage(role="system", content="changing facts"),
                ChatMessage(role="user", content="Question"),
            ],
        }
    )
    body = capture_body(
        request,
        "anthropic",
        Settings.model_validate(
            {"anthropic_api_key": "fixture-key", "anthropic_base_url": "https://fixture.invalid"}
        ),
    )
    assert '"cache_control"' not in json.dumps(body)
