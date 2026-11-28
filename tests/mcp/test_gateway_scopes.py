# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Gateway profiles and dataset bindings apply to discovery and direct protocol calls."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client
from pydantic import TypeAdapter, ValidationError

from datakeel.actions.parameters import PARAMETER_TYPES
from datakeel.core.agent_models import ToolDefinition
from datakeel.core.memory_models import MemoryCreate
from datakeel.core.models import JsonDocument
from datakeel.dataset_store.dataset_service import DatasetInput, create_dataset
from datakeel.mcp import create_server
from datakeel.mcp.catalog import tool_definitions
from datakeel.mcp.options import GatewayOptions, Profile
from datakeel.memory.service import create_memory
from datakeel.ontology.tool_models import ToolOutcome
from datakeel.storage.tool_invocations import list_invocations

if TYPE_CHECKING:
    from datakeel.datasets.views import DatasetView
    from datakeel.storage.database import Database


async def _call(client: Client, name: str, arguments: JsonDocument) -> ToolOutcome:
    response = await client.call_tool(name, arguments.root, raise_on_error=False)
    return ToolOutcome.model_validate(response.structured_content)


@pytest.mark.parametrize("profile", ["readonly", "delivery", "governance", "production", "all"])
def test_profiles_list_only_their_catalog_and_discover_the_same_schemas(
    db: Database, profile: Profile
) -> None:
    """Tool search cannot reveal hidden schemas and only all preserves the complete catalog."""
    options = GatewayOptions(profile=profile)
    expected = {item.name for item in tool_definitions(options)}
    complete = {item.name for item in tool_definitions()}
    assert (expected == complete) == (profile == "all")
    if profile == "readonly":
        assert expected.isdisjoint(PARAMETER_TYPES)
        assert expected.isdisjoint({"write_memory", "update_memory"})
    if profile == "delivery":
        assert "export_dataset" in expected
        assert "manage_users" not in expected
    if profile == "governance":
        assert "query_kg" in expected
        assert "save_revision" not in expected
    if profile == "production":
        assert "save_revision" in expected
        assert "export_dataset" not in expected

    async def scenario() -> None:
        async with Client(create_server(db, options), mode="legacy") as client:
            assert {tool.name for tool in await client.list_tools()} == expected
            result = await _call(client, "tool_search", JsonDocument({"query": "save_revision"}))
            tools = result.content.root["tools"]
            assert isinstance(tools, list)
            returned = {
                item.name for item in TypeAdapter(list[ToolDefinition]).validate_python(tools)
            }
            assert returned <= expected
            assert ("save_revision" in returned) == ("save_revision" in expected)

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "name",
    [
        "delete_files",
        "write_memory",
        "approve_plan",
        "execute_plan",
        "start_workflow",
        "resume_workflow",
    ],
)
def test_hidden_direct_calls_fail_before_mutation_and_are_audited(db: Database, name: str) -> None:
    """Knowing a hidden name never bypasses the profile's invocation allowlist."""

    async def scenario() -> ToolOutcome:
        async with Client(
            create_server(db, GatewayOptions(profile="readonly")), mode="legacy"
        ) as client:
            return await _call(client, name, JsonDocument({}))

    outcome = asyncio.run(scenario())
    assert outcome.status == "FAILED"
    assert "Web UI or CLI" in (outcome.error or "")
    invocation = list_invocations(db)[0]
    assert invocation.id == outcome.invocation_id
    assert invocation.status == "FAILED"
    assert invocation.completed_at is not None


def test_dataset_scope_binds_omitted_reads_and_selections_and_rejects_cross_scope(
    db: Database, dataset: DatasetView
) -> None:
    """Omitted scope is injected; explicit conflicts and unscopable tools fail closed."""
    other = create_dataset(db, DatasetInput(name="Other scope"))
    options = GatewayOptions(dataset_id=dataset.id)

    async def scenario() -> None:
        async with Client(create_server(db, options), mode="legacy") as client:
            names = {tool.name for tool in await client.list_tools()}
            assert {"get_evidence", "get_task", "ask_data", "update_memory"}.isdisjoint(names)
            directory = await _call(client, "list_datasets", JsonDocument({}))
            assert [item.asset_id for item in directory.asset_refs] == [dataset.id]
            healthy = await _call(client, "get_quality", JsonDocument({}))
            assert healthy.status == "SUCCEEDED"
            prepared = await _call(client, "delete_files", JsonDocument({"selection": {}}))
            assert prepared.plan is not None
            assert prepared.plan.manifest.query.dataset_id == dataset.id
            for name, arguments in (
                ("get_quality", {"dataset_id": other.id}),
                ("list_datasets", {"dataset_id": other.id}),
                ("delete_files", {"selection": {"dataset_id": other.id}}),
                ("get_task", {"task_id": "unknown"}),
            ):
                refused = await _call(client, name, JsonDocument(arguments))
                assert refused.status == "FAILED"

    asyncio.run(scenario())
    assert len(list_invocations(db)) == 7
    assert sum(item.status == "FAILED" for item in list_invocations(db)) == 4


def test_scoped_memories_exclude_global_and_other_dataset_entries(
    db: Database, dataset: DatasetView
) -> None:
    """A client cannot widen a dataset gateway by asking to include global memories."""
    create_memory(db, MemoryCreate(content="global"))
    expected = create_memory(db, MemoryCreate(content="local", dataset_id=dataset.id))
    other = create_dataset(db, DatasetInput(name="Other memory scope"))
    create_memory(db, MemoryCreate(content="other", dataset_id=other.id))

    async def scenario() -> None:
        async with Client(
            create_server(db, GatewayOptions(dataset_id=dataset.id)), mode="legacy"
        ) as client:
            result = await _call(client, "search_memories", JsonDocument({"include_global": True}))
            assert result.content.root["count"] == 1
            assert expected.id in str(result.content.root["memories"])

    asyncio.run(scenario())


def test_gateway_options_are_frozen_and_reject_unknown_configuration() -> None:
    """Configuration shares the repository's strict immutable boundary contract."""
    with pytest.raises(ValidationError):
        GatewayOptions.model_validate({"profile": "admin"})
    with pytest.raises(ValidationError):
        GatewayOptions.model_validate({"dataset_id": ""})
    with pytest.raises(ValidationError):
        GatewayOptions.model_validate({"execute": True})
    options = GatewayOptions()
    with pytest.raises(ValidationError):
        options.profile = "readonly"  # type: ignore[misc]  # Exercise runtime frozen validation.
