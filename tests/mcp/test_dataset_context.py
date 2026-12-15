# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise version-bound dataset context through the local gateway and direct reader."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client
from mcp.shared.exceptions import MCPError
from mcp_types import TextResourceContents

from datakeel.actions.service import list_approvals, list_runs
from datakeel.core.errors import AuthorizationError
from datakeel.core.models import AssetRef, FileItem
from datakeel.dataset_store.rows import DatasetRow, VersionRow
from datakeel.mcp import create_server
from datakeel.mcp.context_models import DatasetContext, DocumentationFacts
from datakeel.mcp.dataset_context import dataset_context
from datakeel.mcp.options import GatewayOptions, is_read_only
from datakeel.storage.datasheet_store import publish_in_session, save_document
from datakeel.storage.tool_invocations import list_invocations
from tests.assets.action_helpers import seed_action_source
from tests.assets.entry_helpers import grant, publish, revoke
from tests.storage.datasheet_helpers import dataset_versions, saved_draft

if TYPE_CHECKING:
    from fastmcp.client.transports import FastMCPTransport

    from datakeel.mcp.options import Profile
    from datakeel.storage.database import Database

_URI = "datakeel://datasets/{dataset_id}/context"


async def _read(client: Client[FastMCPTransport], dataset_id: str) -> str:
    contents = await client.read_resource(_URI.format(dataset_id=dataset_id))
    assert len(contents) == 1
    assert isinstance(contents[0], TextResourceContents)
    return contents[0].text


def _publish(db: Database, document_id: str) -> None:
    with db.session() as session:
        assert publish_in_session(session, document_id).published
        session.commit()


def test_context_resource_exposes_only_measured_facts(db: Database) -> None:
    """The resource and direct read agree on the scored manifest and omit raw source data."""
    dataset_id, before, after = dataset_versions(db)
    options = GatewayOptions(profile="readonly", dataset_id=dataset_id)
    expected = dataset_context(db, dataset_id, options)
    assert expected.dataset_id == dataset_id
    assert expected.version_id == after
    assert expected.file_count == 2
    assert expected.modalities == {"text": 1, "image": 1}
    assert expected.quality.score is not None
    assert expected.quality.missing_hashes == expected.quality.repeated_hashes == 0
    assert expected.review.status == "no_batch"
    assert expected.review.suspected_findings is None
    assert "no_annotation_batch" in expected.gaps
    assert expected.delivery == "not_evaluated"
    assert expected.evidence_digest

    async def scenario() -> None:
        async with Client(create_server(db, options), mode="legacy") as client:
            assert _URI in {item.uri_template for item in await client.list_resource_templates()}
            raw = await _read(client, dataset_id)
            assert DatasetContext.model_validate_json(raw) == expected
            assert DatasetContext.model_validate_json(await _read(client, dataset_id)) == expected
            for value in (
                before,
                "unmaterialized",
                "original.txt",
                "new.png",
                "a" * 64,
                "Generated observations",
                "Fixture creator",
            ):
                assert value not in raw

    asyncio.run(scenario())
    assert list_invocations(db) == []
    assert list_approvals(db) == []
    assert list_runs(db) == []


@pytest.mark.parametrize("profile", ["readonly", "delivery", "governance", "production", "all"])
def test_context_suggests_only_visible_reads_in_scope(db: Database, profile: Profile) -> None:
    """Suggestions match live tool discovery, and a foreign URI never discloses existence."""
    dataset_id, _, _ = dataset_versions(db)
    other = seed_action_source(db)
    options = GatewayOptions(profile=profile, dataset_id=dataset_id)

    async def scenario() -> None:
        async with Client(create_server(db, options), mode="legacy") as client:
            context = DatasetContext.model_validate_json(await _read(client, dataset_id))
            assert (
                context.evidence_digest
                == dataset_context(db, dataset_id, GatewayOptions()).evidence_digest
            )
            if profile == "production":
                assert context.next_reads == ()
            else:
                assert "get_quality" in context.next_reads
                assert set(context.next_reads) <= {
                    tool.name for tool in await client.list_tools() if is_read_only(tool.name)
                }
            for identity in (other.dataset_id, "unknown"):
                with pytest.raises(MCPError, match="scope"):
                    await _read(client, identity)

    asyncio.run(scenario())
    with pytest.raises(AuthorizationError, match="scope"):
        dataset_context(db, other.dataset_id, options)


def test_context_rechecks_protected_dataset_on_each_read(db: Database) -> None:
    """Neither an expired grant nor a cached response authorizes protected metadata."""
    source = seed_action_source(db)
    options = GatewayOptions(profile="readonly", dataset_id=source.dataset_id)
    grant(db, source.asset, "expired", "query")
    with pytest.raises(AuthorizationError):
        dataset_context(db, source.dataset_id, options)

    async def scenario() -> None:
        async with Client(create_server(db, options), mode="legacy") as client:
            with pytest.raises(MCPError, match="apply for access"):
                await _read(client, source.dataset_id)
            grant_id = grant(db, source.asset, "valid", "query")
            assert grant_id is not None
            raw = await _read(client, source.dataset_id)
            assert DatasetContext.model_validate_json(raw).version_id == "source-version"
            assert source.marker not in raw
            assert "generated.txt" not in raw
            revoke(db, grant_id)
            with pytest.raises(MCPError, match="apply for access"):
                await _read(client, source.dataset_id)

    asyncio.run(scenario())


def test_context_requires_query_access_to_scored_version(db: Database) -> None:
    """A version policy also applies when the dataset itself has no restrictions."""
    dataset_id, _, after = dataset_versions(db)
    version = publish(db, AssetRef(asset_id=dataset_id, version=after))
    grant(db, version, "wrong_scope", "query")
    with pytest.raises(AuthorizationError, match="active query grant"):
        dataset_context(db, dataset_id, GatewayOptions())
    grant(db, version, "valid", "query")
    assert dataset_context(db, dataset_id, GatewayOptions()).version_id == after


def test_context_prefers_publication_for_exact_version(db: Database) -> None:
    """Neither an older publication nor a newer draft supersedes the current publication."""
    dataset_id, before, after = dataset_versions(db)
    options = GatewayOptions(profile="readonly")
    old = save_document(db, saved_draft(db, dataset_id, before))
    _publish(db, old.id)
    missing = dataset_context(db, dataset_id, options)
    assert missing.documentation == DocumentationFacts(status="missing")
    assert "missing_datasheet" in missing.gaps
    current = save_document(db, saved_draft(db, dataset_id, after))
    draft = dataset_context(db, dataset_id, options)
    assert draft.documentation == DocumentationFacts(status="draft", document_id=current.id)
    assert "unpublished_datasheet" in draft.gaps
    _publish(db, current.id)
    newer = saved_draft(db, dataset_id, after).model_copy(
        update={"created_at": current.created_at + timedelta(minutes=1)}
    )
    save_document(db, newer)
    published = dataset_context(db, dataset_id, options)
    assert published.documentation == DocumentationFacts(status="published", document_id=current.id)
    assert {"missing_datasheet", "unpublished_datasheet"}.isdisjoint(published.gaps)
    assert len({missing.evidence_digest, draft.evidence_digest, published.evidence_digest}) == 3
    assert all(
        value not in published.model_dump_json()
        for value in (newer.id, old.id, "Generated observations", "Fixture creator")
    )


def test_context_uses_scored_version_for_tied_timestamps(db: Database) -> None:
    """The scorer resolves ties by ascending version ID, even if a document is marked stale."""
    dataset_id, _, after = dataset_versions(db)
    with db.session() as session:
        session.add(VersionRow(id="zzz", dataset_id=dataset_id, created_at=300, manifest=[]))
        session.commit()
    current = save_document(db, saved_draft(db, dataset_id, after))
    _publish(db, current.id)
    context = dataset_context(db, dataset_id, GatewayOptions())
    assert context.version_id == after
    assert context.file_count == 2
    assert context.documentation == DocumentationFacts(status="published", document_id=current.id)


def test_context_marks_empty_unversioned_dataset_unknown(db: Database) -> None:
    """Missing observations cannot be mistaken for a clean bill of health."""
    with db.session() as session:
        session.add(DatasetRow(id="empty", name="Empty"))
        session.commit()
    context = dataset_context(db, "empty", GatewayOptions())
    assert context.version_id is None
    assert context.file_count == 0
    assert context.quality.score is context.quality.grade is None
    assert {"no_version", "no_files"} <= set(context.gaps)


def test_context_separates_missing_and_repeated_hashes(db: Database) -> None:
    """Two unknown hashes do not count as duplicates, and arbitrary modality text stays private."""
    files = [
        FileItem(
            path=f"private/{index}",
            filename=f"{index}.txt",
            size=index,
            sha256=checksum,
            modality="private label" if index else "text",
        ).model_dump(mode="json")
        for index, checksum in enumerate(("", "", "b" * 64, "b" * 64))
    ]
    with db.session() as session:
        session.add(DatasetRow(id="partial", name="N" * 200, files=files))
        session.commit()
    context = dataset_context(db, "partial", GatewayOptions())
    assert context.quality.incomplete_files == 1
    assert context.quality.missing_hashes == 2
    assert context.quality.repeated_hashes == 1
    assert "missing_hashes" in context.gaps
    assert "annotation_quality" not in context.next_reads
    assert context.modalities == {"text": 1, "other": 3}
    assert len(context.dataset_name) == 120
    assert "private" not in context.model_dump_json()
