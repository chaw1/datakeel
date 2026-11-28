# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Domain resources and templates expose authorized typed summaries without executing actions."""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client
from mcp.shared.exceptions import MCPError
from mcp_types import TextResourceContents
from pydantic import TypeAdapter

from datakeel.core.memory_models import MemoryCreate, MemoryEntry
from datakeel.dataset_store.dataset_service import DatasetInput, create_dataset
from datakeel.mcp import create_server
from datakeel.mcp.observation_models import PendingPlansView, WorkflowsView
from datakeel.mcp.options import GatewayOptions
from datakeel.mcp.resource_models import DatasetsResource, DatasetSummary
from datakeel.memory.service import create_memory
from datakeel.storage.datasheet_store import save_document
from datakeel.storage.tool_invocations import list_invocations
from tests.assets.action_helpers import seed_action_source
from tests.storage.datasheet_helpers import dataset_versions, saved_draft

if TYPE_CHECKING:
    from datakeel.datasets.views import DatasetView
    from datakeel.storage.database import Database


async def _read(client: Client, uri: str) -> str:
    contents = await client.read_resource(uri)
    assert len(contents) == 1
    assert isinstance(contents[0], TextResourceContents)
    return contents[0].text


def test_resources_discover_templates_and_combine_real_dataset_facts(db: Database) -> None:
    """The template returns measured quality, saved versions and current documentation state."""
    dataset_id, before, after = dataset_versions(db)
    draft = save_document(db, saved_draft(db, dataset_id, before))

    async def scenario() -> None:
        async with Client(create_server(db), mode="legacy") as client:
            uris = {str(item.uri) for item in await client.list_resources()}
            assert {
                "datakeel://agents",
                "datakeel://memories",
                "datakeel://datasets",
                "datakeel://workflows",
                "datakeel://approvals/pending",
            } <= uris
            templates = await client.list_resource_templates()
            assert "datakeel://datasets/{dataset_id}/summary" in {
                item.uri_template for item in templates
            }
            directory = DatasetsResource.model_validate_json(
                await _read(client, "datakeel://datasets")
            )
            assert directory.total == 1
            summary = DatasetSummary.model_validate_json(
                await _read(client, f"datakeel://datasets/{dataset_id}/summary")
            )
            assert summary.dataset.id == dataset_id
            assert summary.version_count == 2
            assert {item.id for item in summary.versions} == {before, after}
            assert summary.quality.file_count == 2
            assert summary.datasheet_count == 1
            assert summary.datasheets[0].id == draft.id
            assert summary.datasheets[0].stale is True
            assert summary.lineage_depth == 1
            assert "manifest" not in summary.model_dump()
            workflows = WorkflowsView.model_validate_json(
                await _read(client, "datakeel://workflows")
            )
            assert "dataset-health" in {item.id for item in workflows.workflows}
            pending = PendingPlansView.model_validate_json(
                await _read(client, "datakeel://approvals/pending")
            )
            assert pending.total == 0

    asyncio.run(scenario())
    assert list_invocations(db) == []


def test_scoped_resources_filter_directory_memories_and_reject_other_templates(
    db: Database, dataset: DatasetView
) -> None:
    """An explicit foreign resource URI cannot bypass the gateway's dataset binding."""
    other = create_dataset(db, DatasetInput(name="Other resource scope"))
    expected = create_memory(db, MemoryCreate(content="scoped", dataset_id=dataset.id))
    create_memory(db, MemoryCreate(content="global"))
    create_memory(db, MemoryCreate(content="foreign", dataset_id=other.id))

    async def scenario() -> None:
        async with Client(
            create_server(db, GatewayOptions(dataset_id=dataset.id)), mode="legacy"
        ) as client:
            directory = DatasetsResource.model_validate_json(
                await _read(client, "datakeel://datasets")
            )
            assert [item.id for item in directory.datasets] == [dataset.id]
            memories = TypeAdapter(list[MemoryEntry]).validate_json(
                await _read(client, "datakeel://memories")
            )
            assert [item.id for item in memories] == [expected.id]
            for identity in (other.id, "missing"):
                with pytest.raises(MCPError, match="scope"):
                    await client.read_resource(f"datakeel://datasets/{identity}/summary")

    asyncio.run(scenario())


def test_resource_grants_hide_protected_datasets_and_deny_their_summary(db: Database) -> None:
    """Native data access rules also guard resource reads, rather than only tool invocations."""
    source = seed_action_source(db)

    async def scenario() -> None:
        async with Client(create_server(db), mode="legacy") as client:
            directory = json.loads(await _read(client, "datakeel://datasets"))
            assert directory["datasets"] == []
            with pytest.raises(MCPError, match="apply for access"):
                await client.read_resource(f"datakeel://datasets/{source.dataset_id}/summary")
            with pytest.raises(MCPError, match="not found"):
                await client.read_resource("datakeel://datasets/missing/summary")

    asyncio.run(scenario())


def test_dataset_directory_reports_truncation_and_total_without_silent_loss(
    db: Database, dataset: DatasetView, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Large directories clearly identify their response cap."""
    from datakeel.mcp.resources import dataset_listing  # noqa: PLC0415

    items = [dataset.model_copy(update={"id": f"generated-{index}"}) for index in range(105)]
    monkeypatch.setattr("datakeel.mcp.resources.list_datasets", lambda _db: items)
    result = dataset_listing(db)
    assert result.total == 105
    assert result.truncated is True
    assert len(result.datasets) == 100
