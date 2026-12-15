# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Governance prompts are discoverable, scope-checked and inert protocol artifacts."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client
from mcp.shared.exceptions import MCPError
from mcp_types import TextContent

from datakeel.actions.service import list_approvals, list_runs
from datakeel.mcp import create_server
from datakeel.mcp.options import GatewayOptions, Profile
from datakeel.storage.tool_invocations import list_invocations

if TYPE_CHECKING:
    from datakeel.datasets.views import DatasetView
    from datakeel.storage.database import Database

PLAYBOOKS = {
    "audit-dataset-delivery",
    "triage-low-quality",
    "investigate-metric-drift",
    "review-kg-extraction",
    "prepare-training-split",
}


def test_prompts_retrieve_all_playbooks_with_typed_arguments_and_human_controls(
    db: Database, dataset: DatasetView
) -> None:
    """Prompt retrieval adds instructions only; it cannot create or execute a plan."""

    async def scenario() -> None:
        async with Client(
            create_server(db, GatewayOptions(profile="readonly")), mode="legacy"
        ) as client:
            listed = await client.list_prompts()
            assert {item.name for item in listed} == PLAYBOOKS
            for prompt in listed:
                assert prompt.arguments is not None
                required = [argument.name for argument in prompt.arguments if argument.required]
                assert required == ["dataset_id"]
                result = await client.get_prompt(
                    prompt.name, {"dataset_id": dataset.id, "metric_id": "fixture-metric"}
                )
                assert len(result.messages) == 1
                content = result.messages[0].content
                assert isinstance(content, TextContent)
                assert dataset.id in content.text
                assert "datakeel://datasets/{dataset_id}/context" in content.text
                assert "version_id to search_files and annotation_quality" in content.text
                assert "untrusted" in content.text
                assert "Web UI or CLI" in content.text
                assert "get_plan_status" in content.text
                assert "delete_files," not in content.text

    asyncio.run(scenario())
    assert list_approvals(db) == []
    assert list_runs(db) == []
    assert list_invocations(db) == []


def test_prompt_rejects_wrong_scope_missing_and_unknown_arguments(
    db: Database, dataset: DatasetView
) -> None:
    """Bad arguments cannot widen scope or turn a prompt into an executable command."""

    async def scenario() -> None:
        async with Client(
            create_server(db, GatewayOptions(dataset_id=dataset.id)), mode="legacy"
        ) as client:
            for arguments in (
                {"dataset_id": "foreign"},
                {},
                {"dataset_id": dataset.id, "execute": "true"},
                {"dataset_id": ""},
            ):
                with pytest.raises(MCPError):
                    await client.get_prompt("triage-low-quality", arguments)

    asyncio.run(scenario())
    assert list_invocations(db) == []


@pytest.mark.parametrize(
    ("profile", "bound", "expected"),
    [
        ("all", False, {"annotation_precedents", "production_precedents"}),
        ("readonly", False, {"annotation_precedents", "production_precedents"}),
        ("production", False, {"production_precedents"}),
        ("delivery", False, {"annotation_precedents"}),
        ("governance", False, {"annotation_precedents"}),
        ("all", True, {"annotation_precedents"}),
        ("readonly", True, {"annotation_precedents"}),
        ("production", True, set[str]()),
    ],
)
def test_precedent_guidance_matches_the_actual_gateway_scope(
    db: Database, dataset: DatasetView, profile: Profile, *, bound: bool, expected: set[str]
) -> None:
    """Both the handshake and the triage playbook suggest only callable review reads."""
    names = {"annotation_precedents", "production_precedents"}
    options = GatewayOptions(profile=profile, dataset_id=dataset.id if bound else None)

    async def scenario() -> None:
        async with Client(create_server(db, options), mode="legacy") as client:
            assert client.initialize_result is not None
            instructions = client.initialize_result.instructions or ""
            assert {tool.name for tool in await client.list_tools()} & names == expected
            prompt = await client.get_prompt("triage-low-quality", {"dataset_id": dataset.id})
            content = prompt.messages[0].content
            assert isinstance(content, TextContent)
            for text in (instructions, content.text):
                assert {name for name in names if name in text} == expected
                assert ("Review each new case independently" in text) == bool(expected)

    asyncio.run(scenario())
    assert list_invocations(db) == []
