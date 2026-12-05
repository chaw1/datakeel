# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Verify xAI Grok OpenAI-compatible chat, reasoning, and visual payloads offline."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import httpx
import pytest
from PIL import Image

from datakeel.core.agent_models import ChatMessage, ContextSegment, ConversationCreate, ModelRequest
from datakeel.core.harness_models import TokenUsage
from datakeel.core.models import JsonDocument
from datakeel.core.provider_settings import ProviderSettings
from datakeel.dataset_store.dataset_service import import_paths, list_files
from datakeel.ontology.tool_models import ToolCallContext
from datakeel.ontology.tooling import invoke_tool
from datakeel.runtime.chat_provider import model_provider

if TYPE_CHECKING:
    from pathlib import Path

    from datakeel.core.vision_models import ImageBlock
    from datakeel.storage.database import Database

pytestmark = pytest.mark.usefixtures("offline_network")


def _vision_block(db: Database, tmp_path: Path) -> ImageBlock:
    image_path = tmp_path / "sample.png"
    Image.new("RGB", (128, 128), (40, 120, 200)).save(image_path)
    dataset = import_paths(db, "Grok vision fixture", [image_path])
    inspected = invoke_tool(
        db,
        "inspect_image_samples",
        JsonDocument({"dataset_id": dataset.id, "file_ids": [list_files(db, dataset.id)[0].id]}),
        ToolCallContext(),
    )
    assert inspected.status == "SUCCEEDED"
    assert len(inspected.images) == 1
    return inspected.images[0]


def _grok_reply() -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [
                {
                    "message": {"role": "assistant", "content": "Sample looks clean."},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 240,
                "completion_tokens": 12,
                "prompt_tokens_details": {"cached_tokens": 60},
            },
        },
    )


def test_xai_grok_endpoint_sends_reasoning_and_visual_evidence_without_network(
    db: Database, tmp_path: Path
) -> None:
    """The api.x.ai adapter encodes Grok model IDs, reasoning_effort, images, and cached usage."""
    block = _vision_block(db, tmp_path)
    captured: list[tuple[str, dict[str, object]]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        captured.append((str(request.url), json.loads(request.content)))
        return _grok_reply()

    request = ModelRequest(
        model="grok-4.7",
        messages=[
            ChatMessage(role="system", content="Audit visual dataset evidence."),
            ChatMessage(
                role="user",
                name="vision_evidence",
                content=block.asset_ref.model_dump_json(),
                images=(block,),
            ),
        ],
        tools=[],
        segments=[ContextSegment(name="vision", kind="volatile", text="", tokens=block.tokens)],
        max_output_tokens=128,
    )
    settings = ProviderSettings.model_validate(
        {"openai_api_key": "fixture-key", "openai_base_url": "https://api.x.ai/v1"}
    )
    with (
        httpx.Client(transport=httpx.MockTransport(respond), trust_env=False) as client,
        model_provider(
            ConversationCreate(provider="openai", model="grok-4.7"),
            settings,
            client,
            {"reasoning_effort": "low"},
        ) as provider,
    ):
        result = provider.complete(request)

    assert len(captured) == 1
    url, body = captured[0]
    assert url == "https://api.x.ai/v1/chat/completions"
    assert body["model"] == "grok-4.7"
    assert body["reasoning_effort"] == "low"
    messages = body["messages"]
    assert isinstance(messages, list)
    content = messages[-1]["content"]
    assert isinstance(content, list)
    assert any(item.get("type") == "image_url" for item in content if isinstance(item, dict))
    assert result.content == "Sample looks clean."
    assert result.usage == TokenUsage(
        input_tokens=240, output_tokens=12, cache_read_tokens=60, cache_write_tokens=0
    )
