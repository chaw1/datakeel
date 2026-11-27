# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Legacy provider imports use the same deterministic harness implementation."""

import pytest

from datakeel.agent.demo import DemoProvider
from datakeel.core.agent_models import ChatMessage, ModelRequest
from datakeel.core.models import JsonDocument
from datakeel.harness.demo_provider import DemoProvider as HarnessDemoProvider


@pytest.mark.parametrize(
    ("text", "facts", "tool", "arguments"),
    [
        ("list datasets", {}, "list_datasets", {}),
        ("quality", {"dataset_id": "generated"}, "get_quality", {"dataset_id": "generated"}),
        ("lineage", {"dataset_id": "generated"}, "get_lineage", {"asset_id": "generated"}),
        (
            "files below 45",
            {"dataset_id": "generated"},
            "search_files",
            {
                "dataset_id": "generated",
                "modality": "text",
                "quality_max": 45.0,
            },
        ),
    ],
)
def test_legacy_demo_import_when_completed_keeps_tool_arguments(
    text: str, facts: dict[str, str], tool: str, arguments: dict[str, object]
) -> None:
    """Exercise the old import against expected tool protocol values, including thresholds."""
    assert DemoProvider is HarnessDemoProvider
    request = ModelRequest(
        model="fake-demo",
        tools=[],
        segments=[],
        messages=[
            ChatMessage(role="user", content=text),
            ChatMessage(role="system", content=JsonDocument(facts).model_dump_json()),
        ],
    )
    response = DemoProvider().complete(request)
    assert len(response.tool_calls) == 1
    assert response.tool_calls[0].name == tool
    assert response.tool_calls[0].arguments.root == arguments
    assert response.stop_reason == "tool_calls"
    assert response.usage.input_tokens == 1
    assert response.usage.output_tokens > 0
