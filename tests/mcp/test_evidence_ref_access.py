# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Source membership, current grants and server-selected scope for evidence references."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client
from mcp.shared.exceptions import MCPError
from mcp_types import ResourceLink, TextResourceContents

from datakeel.actions.service import list_runs as action_runs
from datakeel.core.data_asset_models import AssetUsageQuery
from datakeel.core.evidence_cache import KnowledgeBundle
from datakeel.core.evidence_models import Assertion, EvidenceAnchor, EvidenceValue, ExtractorRef
from datakeel.core.models import AssetRef, FileItem, LineageEvent
from datakeel.dataset_store.rows import DatasetRow, VersionRow
from datakeel.evidence.query_models import EvidenceSample
from datakeel.mcp import create_server
from datakeel.mcp.options import GatewayOptions
from datakeel.storage.data_asset_access import list_usage
from datakeel.storage.evidence_store import record_extraction
from datakeel.storage.harness_service import list_traces
from datakeel.storage.tool_invocations import list_invocations
from datakeel.storage.workflow_store import list_runs as workflow_runs
from tests.assets.entry_helpers import grant, publish, revoke

if TYPE_CHECKING:
    from fastmcp.client.transports import FastMCPTransport
    from pydantic import JsonValue

    from datakeel.mcp.options import Profile
    from datakeel.storage.database import Database


_FIND = "find_evidence_refs"
_CAPTION = "Fixture caption from the original snapshot"
_URI = "datakeel://datasets/alpha/versions/alpha-original/evidence/sample"


def _seed(db: Database, dataset: str) -> None:
    """Two datasets intentionally reuse a file ID, including in a later snapshot."""
    caption = FileItem(id=f"{dataset}-caption", path="caption.txt", filename="caption.txt")
    sample = FileItem(
        id="sample",
        filename="sample.png",
        path="fixture/private.png",
        size=100,
        modality="image",
        metadata={
            "evidence_sample": {
                "sample_key": "sample.png",
                "split": "test",
                "caption": caption.model_dump(mode="json"),
            },
            "split": "test",
            "caption_text": _CAPTION if dataset == "alpha" else "Other dataset caption",
            "object_key": "fixture-object-key",
            "orientation": 1,
            "stored_width": 10,
            "stored_height": 10,
        },
    )
    plain = FileItem(id="plain", path="ordinary.txt", filename="ordinary.txt")
    original = [sample.model_dump(mode="json"), plain.model_dump(mode="json")]
    with db.session() as session:
        session.add(DatasetRow(id=dataset, name=dataset, files=original))
        session.flush()
        session.add(
            VersionRow(
                id=f"{dataset}-original", dataset_id=dataset, created_at=1, manifest=original
            )
        )
        copy = sample.model_copy(update={"metadata": {**sample.metadata, "caption_text": "Later"}})
        session.add(
            VersionRow(
                id=f"{dataset}-later",
                dataset_id=dataset,
                created_at=2,
                manifest=[copy.model_dump(), plain.model_dump()],
            )
        )
        session.commit()


async def _read(client: Client[FastMCPTransport], uri: str) -> EvidenceSample:
    contents = await client.read_resource(uri)
    assert len(contents) == 1
    assert isinstance(contents[0], TextResourceContents)
    return EvidenceSample.model_validate_json(contents[0].text)


def _add_duplicate_peer(db: Database, version: str) -> None:
    subject = AssetRef(asset_type="file", asset_id="sample", version="alpha-original")
    peer = AssetRef(asset_type="file", asset_id="plain", version=version)
    event = LineageEvent(
        idempotency_key="sample-pair",
        event_type="COMPLETE",
        operator="evidence.phash_pair",
        inputs=[peer, subject],
        outputs=[AssetRef(asset_type="knowledge_bundle", asset_id="fixture-bundle")],
        params={"run_id": "pair-run"},
    )
    assertion = Assertion(
        subject=peer,
        object=subject,
        predicate="near_duplicate_of",
        distance=1,
        anchors=tuple(
            EvidenceAnchor(asset_ref=ref, content_revision="a" * 64) for ref in event.inputs
        ),
        extractor=ExtractorRef(id=event.operator, version="1"),
        producer_event_id=event.event_id,
        run_id="pair-run",
    )
    record_extraction(db, event, KnowledgeBundle(run_id="pair-run", assertions=(assertion,)))


def test_peer_sources_require_current_grants_and_respect_locked_dataset(db: Database) -> None:
    """A reference may carry a neighbor from another dataset even when its primary ID is local."""
    _seed(db, "alpha")
    _seed(db, "beta")
    _add_duplicate_peer(db, "beta-original")
    policy = publish(db, AssetRef(asset_id="beta", version="beta-original"))
    query_grant = grant(db, policy, "valid", "query")
    assert query_grant

    async def scenario() -> None:
        async with Client(create_server(db), mode="legacy") as unbound:
            result = await unbound.call_tool(_FIND, {"dataset_id": "alpha"})
            assert any(isinstance(block, ResourceLink) for block in result.content)
            detail = await _read(unbound, _URI)
            assert detail.near_duplicates[0].asset_ref.version == "beta-original"
            options = GatewayOptions(profile="governance", dataset_id="alpha")
            async with Client(create_server(db, options), mode="legacy") as locked:
                with pytest.raises(MCPError):
                    await locked.read_resource(_URI)
                refused = await locked.call_tool(_FIND, {}, raise_on_error=False)
                assert refused.is_error
            revoke(db, query_grant)
            with pytest.raises(MCPError):
                await unbound.read_resource(_URI)

    asyncio.run(scenario())


def test_locked_gateway_accepts_related_source_in_its_own_later_version(db: Database) -> None:
    """A legitimate versioned neighbor can be read with the primary sample still pinned."""
    _seed(db, "alpha")
    _add_duplicate_peer(db, "alpha-later")

    async def scenario() -> None:
        options = GatewayOptions(profile="readonly", dataset_id="alpha")
        async with Client(create_server(db, options), mode="legacy") as client:
            result = await client.call_tool_mcp(_FIND, {})
            assert not result.is_error
            detail = await _read(client, _URI)
            assert detail.source_version == "alpha-original"
            assert detail.near_duplicates[0].asset_ref.version == "alpha-later"

    asyncio.run(scenario())


def test_foreign_caption_anchor_requires_its_own_version_grant(db: Database) -> None:
    """Sidecar IDs appear only in the parent file's metadata, outside the top-level index."""
    _seed(db, "alpha")
    _seed(db, "beta")
    subject = AssetRef(asset_type="file", asset_id="sample", version="alpha-original")
    sidecar = AssetRef(asset_type="file", asset_id="beta-caption", version="beta-original")
    event = LineageEvent(
        idempotency_key="caption-mention",
        event_type="COMPLETE",
        operator="evidence.caption_mentions",
        inputs=[subject, sidecar],
        outputs=[AssetRef(asset_type="knowledge_bundle", asset_id="caption-bundle")],
        params={"run_id": "caption-run"},
    )
    assertion = Assertion(
        subject=subject,
        object=EvidenceValue(concept="scene", value="present"),
        predicate="mentions",
        anchors=(EvidenceAnchor(asset_ref=sidecar, content_revision="b" * 64),),
        extractor=ExtractorRef(id=event.operator, version="1"),
        producer_event_id=event.event_id,
        run_id="caption-run",
    )
    record_extraction(db, event, KnowledgeBundle(run_id="caption-run", assertions=(assertion,)))
    policy = publish(db, AssetRef(asset_id="beta", version="beta-original"))

    async def scenario() -> None:
        async with Client(create_server(db), mode="legacy") as client:
            result = await client.call_tool_mcp(_FIND, {"dataset_id": "alpha"})
            assert result.is_error
            with pytest.raises(MCPError):
                await client.read_resource(_URI)
            assert grant(db, policy, "valid", "query")
            found = await client.call_tool_mcp(_FIND, {"dataset_id": "alpha"})
            assert not found.is_error
            detail = await _read(client, _URI)
            assert detail.assertions[0].anchors[0].asset_ref == sidecar

    asyncio.run(scenario())


def test_issued_link_rechecks_revoked_query_grant_in_same_session(db: Database) -> None:
    """An earlier successful read and a still-active export grant confer no query rights."""
    _seed(db, "alpha")
    policy = publish(db, AssetRef(asset_id="alpha", version="alpha-original"))
    assert grant(db, policy, "valid", "export")
    options = GatewayOptions(profile="readonly", dataset_id="alpha")

    async def scenario() -> None:
        async with Client(create_server(db, options), mode="legacy") as client:
            denied = await client.call_tool(_FIND, {}, raise_on_error=False)
            assert denied.is_error
            query_grant = grant(db, policy, "valid", "query")
            assert query_grant
            found = await client.call_tool(_FIND, {})
            links = [block for block in found.content if isinstance(block, ResourceLink)]
            assert [str(link.uri) for link in links] == [_URI]
            assert found.structured_content is not None
            assert found.structured_content["cards"][0]["split"] == "test"
            uri = str(links[0].uri)
            before = list_usage(db, AssetUsageQuery())
            calls = list_invocations(db)
            detail = await _read(client, uri)
            assert (detail.caption, detail.source_version, detail.split) == (
                _CAPTION,
                "alpha-original",
                "test",
            )
            assert list_invocations(db) == calls
            assert list_usage(db, AssetUsageQuery()) == before
            revoke(db, query_grant)
            with pytest.raises(MCPError):
                await client.read_resource(uri)
            assert (await client.call_tool(_FIND, {}, raise_on_error=False)).is_error

    asyncio.run(scenario())
    assert action_runs(db) == []
    assert workflow_runs(db) == []
    assert list_traces(db) == []
    assert [call.status for call in list_invocations(db) if call.name == _FIND] == [
        "FAILED",
        "SUCCEEDED",
        "FAILED",
    ]


def test_resource_requires_exact_paired_source_even_on_unbound_gateway(db: Database) -> None:
    """A real later snapshot, foreign source version and ordinary file each fail membership."""
    _seed(db, "alpha")
    _seed(db, "beta")

    async def scenario() -> None:
        async with Client(create_server(db), mode="legacy") as client:
            assert (await _read(client, _URI)).caption == _CAPTION
            for uri in (
                _URI.replace("alpha-original", "beta-original"),
                _URI.replace("alpha-original", "alpha-later"),
                _URI.replace("sample", "plain"),
                _URI.replace("sample", "missing"),
            ):
                with pytest.raises(MCPError):
                    await client.read_resource(uri)

    asyncio.run(scenario())


def test_evidence_uri_rejects_noncanonical_wire_strings(db: Database) -> None:
    """Pass raw strings through the session to bypass client-side URL normalization."""
    _seed(db, "alpha")

    async def scenario() -> None:
        async with Client(create_server(db), mode="legacy") as client:
            assert (await _read(client, _URI)).caption == _CAPTION
            for uri in (
                _URI.replace("sample", "%73ample"),
                _URI.replace("sample", "%2573ample"),
                _URI.replace("sample", "other/../sample"),
                _URI.replace("sample", "other/%2e%2e/sample"),
                _URI.replace("sample", "other%252fsample"),
                _URI.replace("sample", "%00"),
                _URI + "?redirect=elsewhere",
                _URI + "#alternate",
                "file:///fixture/sample",
                "https://example.invalid/fixture",
            ):
                with pytest.raises(MCPError):
                    await client.session.read_resource(uri)

    asyncio.run(scenario())


@pytest.mark.parametrize("profile", ["readonly", "governance"])
def test_locked_profile_rejects_scope_and_identity_overrides(
    db: Database, profile: Profile
) -> None:
    """Explicit dataset overrides, arbitrary version selectors and extra authority fail closed."""
    _seed(db, "alpha")
    _seed(db, "beta")
    options = GatewayOptions(profile=profile, dataset_id="alpha")
    invalid: tuple[dict[str, JsonValue], ...] = (
        {"dataset_id": "beta"},
        {"version_ids": ["beta-original"]},
        {"profile": "all"},
        {"actor": "another-user"},
        {"page_size": 21},
        {"page_size": 0},
    )

    async def scenario() -> None:
        async with Client(create_server(db, options), mode="legacy") as client:
            assert (await _read(client, _URI)).caption == _CAPTION
            with pytest.raises(MCPError):
                await client.read_resource(_URI.replace("alpha", "beta"))
            for arguments in invalid:
                result = await client.call_tool(_FIND, arguments, raise_on_error=False)
                assert result.is_error
                assert all(not isinstance(block, ResourceLink) for block in result.content)

    asyncio.run(scenario())
    records = list_invocations(db)
    assert len(records) == len(invalid)
    assert all(r.name == _FIND and r.status == "FAILED" and r.completed_at for r in records)


@pytest.mark.parametrize("profile", ["delivery", "production"])
def test_hidden_profile_cannot_read_known_evidence_uri(db: Database, profile: Profile) -> None:
    """A narrower tool catalog and its resource template enforce the same server profile."""
    _seed(db, "alpha")

    async def scenario() -> None:
        options = GatewayOptions(profile=profile, dataset_id="alpha")
        async with Client(create_server(db, options), mode="legacy") as client:
            assert _FIND not in {tool.name for tool in await client.list_tools()}
            templates = await client.list_resource_templates()
            assert all("/evidence/" not in template.uri_template for template in templates)
            assert (await client.call_tool(_FIND, {}, raise_on_error=False)).is_error
            with pytest.raises(MCPError):
                await client.read_resource(_URI)

    asyncio.run(scenario())
    assert [row.status for row in list_invocations(db)] == ["FAILED"]
