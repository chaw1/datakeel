# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Bounded discovery responses for empty, capped and unreadable generated manifests."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client
from mcp.shared.exceptions import MCPError

from datakeel.core.models import FileItem
from datakeel.dataset_store.datasets import publish_files
from datakeel.dataset_store.rows import DatasetRow, VersionRow
from datakeel.mcp import create_server
from datakeel.mcp.evidence_refs import EvidenceRefPage

if TYPE_CHECKING:
    from datakeel.storage.database import Database


def test_empty_and_selection_capped_pages_report_distinct_boundaries(db: Database) -> None:
    """At the end of a capped selection there is no next page even though truncation is true."""
    files = (
        FileItem(
            id=f"item-{index:04d}",
            path="fixture.png",
            filename="fixture.png",
            metadata={"evidence_sample": {"sample_key": f"sample-{index}", "split": "train"}},
        )
        for index in range(1001)
    )
    with db.session() as session:
        dataset = publish_files(session, "Large generated selection", files).id
        empty = publish_files(session, "Empty generated selection", ()).id
        session.commit()

    async def scenario() -> None:
        async with Client(create_server(db), mode="legacy") as client:
            missing = await client.call_tool_mcp("find_evidence_refs", {})
            assert missing.is_error
            last = await client.call_tool_mcp(
                "find_evidence_refs", {"dataset_id": dataset, "cursor": "item-0998"}
            )
            capped = EvidenceRefPage.model_validate(last.structured_content)
            assert [card.asset_id for card in capped.cards] == ["item-0999"]
            assert capped.total == 1000
            assert capped.truncated
            assert capped.next_cursor is None
            result = await client.call_tool_mcp("find_evidence_refs", {"dataset_id": empty})
            page = EvidenceRefPage.model_validate(result.structured_content)
            assert (page.cards, page.total, page.next_cursor, page.truncated) == (
                (),
                0,
                None,
                False,
            )

    asyncio.run(scenario())


def test_unreadable_source_omits_storage_data_from_protocol_errors(db: Database) -> None:
    """A persisted validation error can contain the rejected value even before a card exists."""
    private_value = "generated-private-object-key"
    with db.session() as session:
        session.add(DatasetRow(id="broken-source", name="Fixture"))
        session.flush()
        session.add(
            VersionRow(
                id="broken-version",
                dataset_id="broken-source",
                manifest=[{"id": "broken", "filename": "a", "path": "a", "size": private_value}],
            )
        )
        session.commit()

    async def scenario() -> None:
        async with Client(create_server(db), mode="legacy") as client:
            result = await client.call_tool_mcp(
                "find_evidence_refs", {"dataset_id": "broken-source"}
            )
            assert result.is_error
            assert result.structured_content is None
            assert private_value not in result.model_dump_json()
            uri = "datakeel://datasets/broken-source/versions/broken-version/evidence/broken"
            with pytest.raises(MCPError) as caught:
                await client.read_resource(uri)
            assert private_value not in str(caught.value)

    asyncio.run(scenario())
