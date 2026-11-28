# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Verify version-pinned evidence discovery with an SDK client across real transports."""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING

import pytest
from jsonschema import Draft202012Validator, validate
from mcp_types import ResourceLink, TextContent, TextResourceContents

from datakeel.core.evidence_models import EvidenceValue
from datakeel.evidence.query_models import EvidenceSample
from datakeel.mcp.evidence_refs import EvidenceRefPage
from datakeel.mcp.options import GatewayOptions
from datakeel.persistence import migrate
from datakeel.persistence.task_queue import DatabaseQueue
from datakeel.pipeline.evidence import evidence_pipeline
from datakeel.sample_evidence.generator import generate_samples
from datakeel.storage.database import Database
from datakeel.storage.evidence_import import import_evidence_samples, source_manifest
from datakeel.worker.runner import execute
from tests.mcp.transport_fixtures import HttpMode, ProtocolClient, loopback_client, stdio_client

if TYPE_CHECKING:
    from pathlib import Path

    from mcp_types import Tool

    from datakeel.mcp.evidence_refs import EvidenceRefCard


def _seed_evidence(db: Database, directory: Path) -> str:
    generate_samples(directory, samples=21)
    dataset = import_evidence_samples(db, "Evidence reference fixture", directory)
    queue = DatabaseQueue(db)
    queue.submit(dataset.id, f"reference-fixture:{dataset.id}", evidence_pipeline())
    lease = queue.claim()
    assert lease is not None
    assert execute(queue, lease)
    return dataset.id


async def _page(
    client: ProtocolClient, tool: Tool, cursor: str | None, private_values: set[str]
) -> EvidenceRefPage:
    response = await client.call_tool_mcp(tool.name, {"cursor": cursor} if cursor else {})
    assert not response.is_error
    assert tool.output_schema is not None
    validate(response.structured_content, tool.output_schema, cls=Draft202012Validator)
    page = EvidenceRefPage.model_validate(response.structured_content)
    texts = [block.text for block in response.content if isinstance(block, TextContent)]
    links = [block for block in response.content if isinstance(block, ResourceLink)]
    assert len(texts) == 1
    assert json.loads(texts[0]) == response.structured_content
    assert [str(link.uri) for link in links] == [card.uri for card in page.cards]
    assert all(link.mime_type == "application/json" for link in links)
    assert len(response.content) == 1 + len(page.cards)
    wire = response.model_dump_json(by_alias=True, exclude_none=True)
    assert len(wire.encode()) < 2048 * (len(page.cards) + 1)
    assert all(value not in wire for value in private_values)
    return page


async def _check_detail(client: ProtocolClient, card: EvidenceRefCard) -> None:
    contents = await client.read_resource(card.uri)
    assert len(contents) == 1
    detail = contents[0]
    assert isinstance(detail, TextResourceContents)
    assert str(detail.uri) == card.uri
    assert detail.mime_type == "application/json"
    sample = EvidenceSample.model_validate_json(detail.text)
    assert (sample.dataset_id, sample.asset_ref.asset_id, sample.source_version) == (
        card.dataset_id,
        card.asset_id,
        card.source_version,
    )
    assert sample.asset_ref.version == card.source_version
    assert sample.caption
    assert "Generated scene" in sample.caption
    assert sample.assertions
    assert set(card.evidence_states) == {
        assertion.object.value
        for assertion in sample.assertions
        if isinstance(assertion.object, EvidenceValue) and assertion.status != "rejected"
    }
    assert set(card.assertion_statuses) == {
        assertion.status for assertion in sample.assertions if assertion.status != "rejected"
    }
    assert (card.quality, card.split) == (sample.quality_score, sample.split)


async def _check_protocol(
    client: ProtocolClient, db: Database, dataset_id: str, tmp_path: Path
) -> None:
    assert client.initialize_result is not None
    assert client.initialize_result.protocol_version == "2025-11-25"
    tools = {item.name: item for item in await client.list_tools()}
    tool = tools["find_evidence_refs"]
    assert tool.annotations
    assert tool.annotations.read_only_hint
    assert tool.input_schema["additionalProperties"] is False
    assert "get_evidence" not in tools
    templates = {item.uri_template for item in await client.list_resource_templates()}
    assert "datakeel://datasets/{dataset_id}/versions/{source_version}/evidence/{asset_id}" in (
        templates
    )
    version, files = source_manifest(db, dataset_id)
    private_values = {
        "Generated scene",
        str(tmp_path),
        *(item.filename for item in files),
        *(i.path for i in files),
    }
    first = await _page(client, tool, None, private_values)
    assert len(first.cards) == 20
    assert first.total == 21
    assert first.next_cursor is not None
    second = await _page(client, tool, first.next_cursor, private_values)
    assert len(second.cards) == 1
    assert second.total == 21
    assert second.next_cursor is None
    assert not first.truncated
    assert not second.truncated
    cards = first.cards + second.cards
    assert [card.asset_id for card in cards] == sorted(item.id for item in files)
    assert all(card.dataset_id == dataset_id and card.source_version == version for card in cards)
    assert all(
        card.uri == f"datakeel://datasets/{dataset_id}/versions/{version}/evidence/{card.asset_id}"
        for card in cards
    )
    await _check_detail(client, second.cards[0])


def test_evidence_refs_stdio_pages_then_reads_pinned_detail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Negotiate over two subprocess pipes with the CLI's server-selected readonly scope."""
    monkeypatch.setenv("DATAKEEL_HOME", str(tmp_path / "home"))
    database_url = f"sqlite:///{tmp_path / 'evidence.db'}"
    db = Database(database_url)

    async def scenario(dataset_id: str) -> None:
        async with stdio_client(
            tmp_path, database_url, "--dataset", dataset_id, "--profile", "readonly"
        ) as client:
            await _check_protocol(client, db, dataset_id, tmp_path)

    try:
        migrate(db)
        asyncio.run(scenario(_seed_evidence(db, tmp_path / "samples")))
    finally:
        db.engine.dispose()


@pytest.mark.parametrize("transport_name", ["streamable-http", "sse"])
def test_evidence_refs_loopback_pages_then_reads_pinned_detail(
    db: Database, tmp_path: Path, transport_name: HttpMode
) -> None:
    """Read from a generated dataset through a governance gateway bound to a loopback socket."""
    dataset_id = _seed_evidence(db, tmp_path / "samples")

    async def scenario() -> None:
        options = GatewayOptions(profile="governance", dataset_id=dataset_id)
        async with loopback_client(db, transport_name, options) as client:
            await _check_protocol(client, db, dataset_id, tmp_path)

    asyncio.run(scenario())
