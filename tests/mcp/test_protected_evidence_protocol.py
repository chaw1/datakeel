# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise the external identity and restricted MCP surface over real loopback HTTP."""

from __future__ import annotations

import asyncio
import logging
import socket
from collections import Counter
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

import httpx2
import pytest
import uvicorn
from fastmcp import Client, telemetry
from fastmcp.client.transports import ClientTransport, StreamableHttpTransport
from mcp.shared.exceptions import MCPError
from mcp_types import Implementation, ResourceLink, TextResourceContents
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind

from datakeel.actions.service import list_runs as action_runs
from datakeel.core.data_asset_models import AssetUsageQuery
from datakeel.core.models import AssetRef, FileItem
from datakeel.dataset_store.datasets import publish_files
from datakeel.dataset_store.rows import VersionRow
from datakeel.evidence.query_models import EvidenceSample
from datakeel.mcp import create_protected_server
from datakeel.mcp.evidence_uri import EVIDENCE_URI_TEMPLATE, evidence_uri
from datakeel.storage.data_asset_access import list_usage
from datakeel.storage.evidence_import import source_manifest
from datakeel.storage.tool_invocations import list_invocations
from datakeel.storage.workflow_store import list_runs as workflow_runs
from tests.assets.entry_helpers import grant, publish, revoke
from tests.mcp.test_protected_evidence_auth import PRIVATE_NOTE, IssuerFixture
from tests.mcp.transport_fixtures import ProtocolClient, ReadyServer

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator
    from typing import Literal

    from pydantic import JsonValue

    from datakeel.storage.database import Database


FIND = "find_evidence_refs"
CAPTION = "Synthetic caption for the protected response"


def seed_sample(db: Database, name: str = "primary") -> AssetRef:
    """Publish a synthetic paired image and return its original version identity."""
    sample = FileItem(
        id=f"{name}-image",
        filename="image.png",
        path="generated/image.png",
        modality="image",
        metadata={
            "evidence_sample": {"sample_key": "image", "split": "val"},
            "caption_text": CAPTION,
        },
    )
    with db.session() as session:
        dataset = publish_files(session, name, [sample], paired=True)
        session.commit()
    version, _ = source_manifest(db, dataset.id)
    return AssetRef(asset_id=dataset.id, version=version)


def protect_sample(db: Database, source: AssetRef) -> str:
    """Give only operator A the query grant, plus a tripwire grant for the local actor."""
    policy = publish(db, source)
    assert grant(db, policy, "valid", "query", subject="local")
    grant_id = grant(db, policy, "valid", "query", subject="operator-a")
    assert grant_id
    return grant_id


@asynccontextmanager
async def listener(
    db: Database, issuer: IssuerFixture, dataset_id: str | None = None
) -> AsyncGenerator[str]:
    """Serve the protected factory at its configured path on a random loopback port."""
    gateway = create_protected_server(db, issuer.config, dataset_id=dataset_id)
    app = gateway.http_app()
    server = ReadyServer(uvicorn.Config(app, log_config=None, access_log=False))
    with socket.socket() as listener_socket:
        listener_socket.bind(("127.0.0.1", 0))
        task = asyncio.create_task(server.serve(sockets=[listener_socket]))
        try:
            await asyncio.wait_for(server.ready.wait(), timeout=10)
            yield f"http://127.0.0.1:{listener_socket.getsockname()[1]}{issuer.config.resource_path}"
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, timeout=5)


def _local_http(
    headers: dict[str, str] | None = None,
    timeout: httpx2.Timeout | None = None,
    auth: httpx2.Auth | None = None,
    *,
    follow_redirects: bool = False,
) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(
        headers=headers,
        timeout=timeout,
        auth=auth,
        follow_redirects=follow_redirects,
        trust_env=False,
    )


def protocol_client(
    url: str, token: str, *, mode: Literal["auto", "legacy"] = "legacy"
) -> ProtocolClient:
    """Give both logical clients the privileged reader's name, with different bearer tokens."""
    return Client[ClientTransport](
        StreamableHttpTransport(url, auth=token, httpx_client_factory=_local_http),
        mode=mode,
        client_info=Implementation(name="operator-a", version="1"),
    )


async def discover(client: ProtocolClient, dataset_id: str) -> str:
    """Resolve a real returned link and require its versioned identity."""
    result = await client.call_tool_mcp(FIND, {"dataset_id": dataset_id})
    assert not result.is_error
    links = [block for block in result.content if isinstance(block, ResourceLink)]
    assert len(links) == 1
    return str(links[0].uri)


async def authorized_read(client: ProtocolClient, uri: str) -> bool:
    """Classify only an MCP refusal or a validated detail for this exact resource."""
    try:
        contents = await client.read_resource(uri)
    except MCPError:
        return False
    assert len(contents) == 1
    assert isinstance(contents[0], TextResourceContents)
    sample = EvidenceSample.model_validate_json(contents[0].text)
    assert str(contents[0].uri) == uri
    assert sample.caption == CAPTION
    assert evidence_uri(sample.dataset_id, sample.source_version, sample.asset_ref.asset_id) == uri
    return True


async def _assert_surface(client: ProtocolClient) -> None:
    assert client.initialize_result
    assert client.initialize_result.protocol_version == "2025-11-25"
    tools = await client.list_tools()
    assert [tool.name for tool in tools] == [FIND]
    assert tools[0].annotations
    assert tools[0].annotations.read_only_hint
    assert [t.uri_template for t in await client.list_resource_templates()] == [
        EVIDENCE_URI_TEMPLATE
    ]
    assert await client.list_resources() == []
    assert await client.list_prompts() == []
    for tool in ("search_memories", "get_plan_status", "write_memory", "delete_files"):
        denied = await client.call_tool_mcp(tool, {})
        assert denied.is_error
    with pytest.raises(MCPError):
        await client.read_resource("datakeel://datasets")
    with pytest.raises(MCPError):
        await client.get_prompt("review-kg-extraction", {"dataset_id": "test"})


def test_same_client_name_maps_each_list_find_and_read_to_token_actor(
    db: Database, offline_network: None
) -> None:
    """Check live grants, audit attribution and a restricted profile with a known old URI."""
    issuer = IssuerFixture(db)
    source = seed_sample(db)
    query_grant = protect_sample(db, source)

    async def scenario() -> None:
        async with (
            listener(db, issuer, source.asset_id) as url,
            protocol_client(url, issuer.token()) as reader,
            protocol_client(url, issuer.token("subject-b")) as other,
        ):
            await _assert_surface(reader)
            assert [tool.name for tool in await other.list_tools()] == [FIND]
            uri = await discover(reader, source.asset_id)
            assert (await other.call_tool_mcp(FIND, {})).is_error
            assert (await other.call_tool_mcp(FIND, {"actor": "operator-a"})).is_error
            assert (await other.call_tool_mcp(FIND, {}, meta={"actor": "operator-a"})).is_error
            assert await asyncio.gather(
                authorized_read(reader, uri), authorized_read(other, uri)
            ) == [True, False]
            revoke(db, query_grant)
            assert not await authorized_read(reader, uri)
            assert (await reader.call_tool_mcp(FIND, {})).is_error

    asyncio.run(scenario())
    records = list_invocations(db)
    counts = Counter((r.name, r.actor, r.status) for r in records)
    for actor in ("operator-a", "operator-b"):
        assert counts["tools/list", actor, "SUCCEEDED"] >= 1
    assert counts["resources/read", "operator-a", "SUCCEEDED"] == 1
    assert counts["resources/read", "operator-a", "FAILED"] >= 1
    assert counts["resources/read", "operator-b", "FAILED"] == 1
    assert counts[FIND, "operator-a", "SUCCEEDED"] == 1
    assert counts[FIND, "operator-a", "FAILED"] == 1
    assert counts[FIND, "operator-b", "FAILED"] == 3
    assert {r.actor for r in records} == {"operator-a", "operator-b"}
    usages = list_usage(db, AssetUsageQuery())
    assert {(u.actor, u.grant_id, u.scope, u.entry) for u in usages} == {
        ("operator-a", query_grant, "query", "mcp")
    }
    assert not action_runs(db)
    assert not workflow_runs(db)


def test_auto_negotiation_lists_and_reads_with_per_request_authorization(
    db: Database, offline_network: None
) -> None:
    """Exercise the SDK's newest negotiated revision and re-read a link after revocation."""
    issuer = IssuerFixture(db)
    source = seed_sample(db)
    query_grant = protect_sample(db, source)

    async def scenario() -> None:
        async with (
            listener(db, issuer) as url,
            protocol_client(url, issuer.token(), mode="auto") as reader,
        ):
            assert reader.protocol_version == "2026-07-28"
            assert [tool.name for tool in await reader.list_tools()] == [FIND]
            uri = await discover(reader, source.asset_id)
            assert await authorized_read(reader, uri)
            revoke(db, query_grant)
            assert not await authorized_read(reader, uri)

    asyncio.run(scenario())


def test_read_and_discovery_reject_mismatched_dataset_and_version(
    db: Database, offline_network: None
) -> None:
    """Use real versions of two datasets plus a later snapshot containing the very same image."""
    issuer = IssuerFixture(db)
    source = seed_sample(db)
    other = seed_sample(db, "other")
    assert source.version
    assert other.version
    _, files = source_manifest(db, source.asset_id)
    with db.session() as session:
        newer = VersionRow(dataset_id=source.asset_id, manifest=[f.model_dump() for f in files])
        session.add(newer)
        session.commit()
        newer_id = newer.id

    async def scenario() -> None:
        async with (
            listener(db, issuer, source.asset_id) as url,
            protocol_client(url, issuer.token()) as reader,
        ):
            uri = await discover(reader, source.asset_id)
            assert await authorized_read(reader, uri)
            assert (await reader.call_tool_mcp(FIND, {"dataset_id": other.asset_id})).is_error
            assert source.version
            assert other.version
            forged = (
                uri.replace(source.version, other.version),
                uri.replace(source.version, newer_id),
                evidence_uri(other.asset_id, other.version, "other-image"),
            )
            for candidate in forged:
                assert not await authorized_read(reader, candidate)
            invalid: tuple[dict[str, JsonValue], ...] = ({"aud": url}, {"profile": "all"})
            for arguments in invalid:
                assert (await reader.call_tool_mcp(FIND, arguments)).is_error

    asyncio.run(scenario())


async def _misplaced_credentials(http: httpx2.AsyncClient, url: str, bearer: str) -> str:
    """Reject credentials accidentally pasted into protocol arguments, URIs or prompt names."""
    headers = {
        "Authorization": f"Bearer {bearer}",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-11-25",
    }
    requests = (
        ("tools/call", {"name": FIND, "arguments": {"access_token": bearer}}),
        ("resources/read", {"uri": f"datakeel://unsupported/{PRIVATE_NOTE}"}),
        ("prompts/get", {"name": PRIVATE_NOTE}),
    )
    errors: list[str] = []
    for method, params in requests:
        result = await http.post(
            url,
            headers=headers,
            json={"jsonrpc": "2.0", "id": 5, "method": method, "params": params},
        )
        assert result.status_code == 200
        body = result.json()
        assert "error" in body or body["result"]["isError"]
        errors.append(result.text)
    return "".join(errors)


def test_authorization_material_absent_from_debug_logs_protocol_audit_and_otlp(
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    offline_network: None,
) -> None:
    """Serialize real FastMCP spans to OTLP while exercising success and both denial layers."""
    source = seed_sample(db)
    protect_sample(db, source)
    issuer = IssuerFixture(db)
    tokens = (issuer.token(), issuer.token("subject-b"), issuer.token(omit=("exp",)))
    provider = TracerProvider(shutdown_on_exit=False)
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(telemetry, "otel_get_tracer", provider.get_tracer)
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="fastmcp.server.mixins.mcp_operations")

    async def scenario() -> str:
        async with (
            listener(db, issuer) as url,
            protocol_client(url, tokens[0]) as reader,
            protocol_client(url, tokens[1]) as other,
            httpx2.AsyncClient(trust_env=False) as http,
        ):
            uri = await discover(reader, source.asset_id)
            assert await authorized_read(reader, uri)
            with pytest.raises(MCPError) as caught:
                await other.read_resource(uri)
            denied = await other.call_tool_mcp(FIND, {"dataset_id": source.asset_id})
            assert denied.is_error
            rejected = await http.post(url, headers={"Authorization": f"Bearer {tokens[2]}"})
            assert rejected.status_code == 401
            errors = str(caught.value) + denied.model_dump_json() + rejected.text
            return (
                errors + str(rejected.headers) + await _misplaced_credentials(http, url, tokens[0])
            )

    try:
        errors = asyncio.run(scenario())
        spans = exporter.get_finished_spans()
        read_actors = {
            actor
            for span in spans
            if span.kind == SpanKind.SERVER
            and span.attributes
            and span.attributes.get("mcp.method.name") == "resources/read"
            and isinstance(actor := span.attributes.get("enduser.id"), str)
        }
        assert read_actors == {"operator-a", "operator-b"}
        otlp = encode_spans(spans).SerializeToString()
        audit = "\n".join(row.model_dump_json() for row in list_invocations(db))
        observed = (caplog.text + errors + audit).encode() + otlp
        # Include the unencoded private claim, the encoded claims and the complete JWT.
        for value in (*tokens, *(token.split(".")[1] for token in tokens), PRIVATE_NOTE):
            assert value.encode() not in observed
    finally:
        provider.shutdown()
