# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise trace selection, redaction and dataset ownership through the MCP protocol."""

from __future__ import annotations

import asyncio
import json
import re
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client
from jsonschema import Draft202012Validator, validate
from mcp_types import TextContent

from datakeel.core.agent_models import Conversation, ConversationCreate
from datakeel.core.harness_models import BudgetRequest, TokenUsage, TraceInput
from datakeel.core.models import AssetRef, new_id
from datakeel.harness.service import reserve, settle
from datakeel.mcp import create_server
from datakeel.mcp.options import GatewayOptions, Profile
from datakeel.mcp.trace_tree_tool import TraceTreeView
from datakeel.ontology.tool_models import ToolOutcome
from datakeel.persistence import migrate
from datakeel.storage import conversation_store
from datakeel.storage.conversation_rows import ConversationRow
from datakeel.storage.database import Database
from datakeel.storage.identity_sessions import bind_session_actor
from datakeel.storage.tool_invocations import list_invocations
from tests.assets.entry_helpers import grant, publish, revoke
from tests.harness.test_trace_tree_fixtures import history, snapshot
from tests.mcp.transport_fixtures import stdio_client

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from fastmcp.client.transports import FastMCPTransport

    from datakeel.datasets.views import DatasetView
    from datakeel.mcp.trace_tree_tool import TraceNode

_TOOL = "get_trace_tree"


def _walk(node: TraceNode) -> Iterator[TraceNode]:
    yield node
    for child in node.children:
        yield from _walk(child)


def _session(db: Database, dataset: str | None, parent: str | None = None) -> Conversation:
    return conversation_store.store(
        db,
        Conversation(
            id=new_id(),
            config=ConversationCreate(dataset_id=dataset),
            parent_conversation_id=parent,
            root_conversation_id=parent,
            depth=int(parent is not None),
        ),
    )


async def _observe(client: Client[FastMCPTransport], identifier: str) -> ToolOutcome:
    wire = await client.call_tool_mcp(_TOOL, {"conversation_id": identifier})
    outcome = ToolOutcome.model_validate(wire.structured_content)
    assert bool(wire.is_error) == (outcome.status == "FAILED")
    return outcome


def test_execution_history_returns_stable_redacted_hierarchy(db: Database) -> None:
    """Real delegation, settlement, failure and unfinished tool facts survive projection."""
    facts = history(db)
    before = snapshot(db)

    async def scenario() -> TraceTreeView:
        async with Client(create_server(db), mode="legacy") as client:
            result = await client.call_tool_mcp(_TOOL, {"conversation_id": facts.root})
            assert not result.is_error
            wire = result.model_dump_json()
            for private in (*facts.secrets, facts.root, facts.analyst, facts.failed):
                assert private not in wire
            outcome = ToolOutcome.model_validate(result.structured_content)
            assert outcome.status == "SUCCEEDED"
            assert outcome.plan is outcome.run is None
            assert outcome.content == (await _observe(client, facts.root)).content
            return TraceTreeView.model_validate(outcome.content.root)

    (root,) = asyncio.run(scenario()).roots
    nodes = list(_walk(root))
    assert root.kind == "root"
    assert len({n.trace_id for n in nodes}) == 1
    assert re.fullmatch("[a-f0-9]{32}", root.trace_id)
    assert len({n.span_id for n in nodes}) == len(nodes)
    assert all(re.fullmatch("[a-f0-9]{16}", n.span_id) for n in nodes)
    assert sum(n.kind == "model" for n in nodes) == len(facts.models)
    (main,) = [child for child in root.children if child.kind == "agent"]
    specialists = {child.label: child for child in main.children if child.kind == "agent"}
    assert set(specialists) == {"catalog-analyst", "evidence-reviewer"}
    analyst, reviewer = specialists["catalog-analyst"], specialists["evidence-reviewer"]
    assert any(n.label == "search_files" and n.status == "FAILED" for n in analyst.children)
    delegates = {n.span_id for n in main.children if n.label == "delegate_agent"}
    assert {link.span_id for n in specialists.values() for link in n.links} == delegates
    assert any(e.name == "datakeel.tool.started" for e in reviewer.events)
    assert any(e.label == "RESUME_DENIED" for e in main.events)
    after = snapshot(db)
    # Protocol calls append their normal invocation audits; the execution history is unchanged.
    assert before[:3] + before[4:] == after[:3] + after[4:]
    calls = [item for item in list_invocations(db) if item.name == _TOOL]
    assert [item.status for item in calls] == ["SUCCEEDED", "SUCCEEDED"]


@pytest.mark.parametrize(
    ("profile", "visible"),
    [
        ("all", True),
        ("readonly", True),
        ("governance", False),
        ("delivery", False),
        ("production", False),
    ],
)
def test_profile_applies_to_discovery_and_direct_calls(
    db: Database, profile: Profile, *, visible: bool
) -> None:
    """The catalog, protocol hints and dispatcher agree on each profile's permission."""
    session = _session(db, "local-fixture")

    async def scenario() -> None:
        options = GatewayOptions(profile=profile, dataset_id="local-fixture")
        async with Client(create_server(db, options), mode="legacy") as client:
            listed = {tool.name: tool for tool in await client.list_tools()}
            assert (_TOOL in listed) == visible
            assert {"approve_plan", "execute_plan", "start_workflow", "resume_workflow"}.isdisjoint(
                listed
            )
            if visible:
                tool = listed[_TOOL]
                assert tool.annotations is not None
                assert tool.annotations.read_only_hint
                assert tool.annotations.idempotent_hint
                assert not tool.annotations.destructive_hint
                assert tool.input_schema["required"] == ["conversation_id"]
                assert set(tool.input_schema["properties"]) == {"conversation_id"}
                assert tool.input_schema["additionalProperties"] is False
            result = await _observe(client, session.id)
            assert (result.status == "SUCCEEDED") == visible
            assert result.content.root == ({"roots": []} if visible else {})

    asyncio.run(scenario())


def test_scoped_gateway_checks_the_persisted_session_and_related_family(db: Database) -> None:
    """Both child and parent views fail closed if their selected tree crosses a dataset."""
    owned = _session(db, "in-scope")
    child = _session(db, "in-scope", owned.id)
    mixed = _session(db, "in-scope")
    foreign_child = _session(db, "other", mixed.id)
    orphan = _session(db, None)
    foreign_actor = _session(db, "in-scope")
    bind_session_actor(db, foreign_actor.id, "another-actor")

    async def scenario() -> None:
        options = GatewayOptions(profile="readonly", dataset_id="in-scope")
        async with Client(create_server(db, options), mode="legacy") as client:
            for identifier in (owned.id, child.id):
                result = await _observe(client, identifier)
                assert result.status == "SUCCEEDED"
                assert TraceTreeView.model_validate(result.content.root).roots
            for identifier in (mixed.id, foreign_child.id, orphan.id, foreign_actor.id, new_id()):
                denied = await _observe(client, identifier)
                assert denied.status == "FAILED"
                assert denied.content.root == {}
                assert identifier not in denied.model_dump_json()
            override = await client.call_tool_mcp(
                _TOOL, {"conversation_id": foreign_child.id, "dataset_id": "other"}
            )
            assert override.is_error
            assert foreign_child.id not in override.model_dump_json()

    asyncio.run(scenario())


def test_scoped_gateway_rejects_cross_dataset_billing_links(db: Database) -> None:
    """A billing ID by itself cannot establish ownership of the recorded model session."""
    billed, source = _session(db, "in-scope"), _session(db, "other")
    reservation = reserve(
        db,
        BudgetRequest(
            conversation_id=billed.id, model="fake-script", input_tokens=0, max_output_tokens=1
        ),
    )
    settle(
        db,
        reservation.id,
        TraceInput(
            conversation_id=source.id,
            accounting_conversation_id=billed.id,
            model="fake-script",
            provider="fake",
            turn=1,
            usage=TokenUsage(),
            segments=[],
            latency_ms=1,
            tool_calls=0,
            stop_reason="stop",
        ),
    )

    async def scenario() -> None:
        for selected in (billed, source):
            options = GatewayOptions(dataset_id=selected.config.dataset_id)
            async with Client(create_server(db, options), mode="legacy") as client:
                outcome = await _observe(client, selected.id)
                assert outcome.status == "FAILED"
                assert not outcome.content.root

    asyncio.run(scenario())


def test_repeated_read_rechecks_the_dataset_grant(db: Database, dataset: DatasetView) -> None:
    """Revoking access must also close an already connected trace observer."""
    policy = publish(db, AssetRef(asset_id=dataset.id))
    root = _session(db, dataset.id)

    async def scenario() -> None:
        async with Client(create_server(db), mode="legacy") as client:
            assert (await _observe(client, root.id)).status == "FAILED"
            grant_id = grant(db, policy, "valid", "query")
            assert grant_id is not None
            assert (await _observe(client, root.id)).status == "SUCCEEDED"
            revoke(db, grant_id)
            assert (await _observe(client, root.id)).status == "FAILED"

    asyncio.run(scenario())


def test_stdio_dataset_id_option_enforces_the_binding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real CLI process admits its own session and rejects an unrelated conversation."""
    monkeypatch.setenv("DATAKEEL_HOME", str(tmp_path / "home"))
    url = f"sqlite:///{tmp_path / 'gateway.db'}"
    db = Database(url)
    try:
        migrate(db)
        owned, foreign = _session(db, "in-scope"), _session(db, "other")

        async def scenario() -> None:
            async with stdio_client(
                tmp_path, url, "--profile", "readonly", "--dataset-id", "in-scope"
            ) as client:
                tool = next(tool for tool in await client.list_tools() if tool.name == _TOOL)
                assert tool.output_schema is not None
                Draft202012Validator.check_schema(tool.output_schema)
                for session, expected in ((owned, "SUCCEEDED"), (foreign, "FAILED")):
                    response = await client.call_tool_mcp(_TOOL, {"conversation_id": session.id})
                    validate(
                        response.structured_content, tool.output_schema, cls=Draft202012Validator
                    )
                    (fallback,) = response.content
                    assert isinstance(fallback, TextContent)
                    assert json.loads(fallback.text) == response.structured_content
                    outcome = ToolOutcome.model_validate(response.structured_content)
                    assert outcome.status == expected

        asyncio.run(scenario())
    finally:
        db.engine.dispose()


def test_malformed_request_and_persisted_data_leave_no_private_protocol_error(db: Database) -> None:
    """Raw rejected arguments and malformed stored fields can both contain private text."""
    marker = "private-trace-fixture-value"
    malformed = _session(db, "local-fixture")
    with db.session() as session:
        row = session.get(ConversationRow, malformed.id)
        assert row is not None
        row.payload = {**row.payload, "messages": [{"role": marker, "content": marker}]}
        session.commit()

    async def scenario() -> None:
        async with Client(create_server(db), mode="legacy") as client:
            for arguments in (
                {"conversation_id": malformed.id},
                {"conversation_id": marker},
                {"conversation_id": [marker]},
                {"conversation_id": malformed.id, "unexpected": marker},
            ):
                response = await client.call_tool_mcp(_TOOL, arguments)
                assert response.is_error
                assert marker not in response.model_dump_json()

    asyncio.run(scenario())


@pytest.mark.parametrize("operation", ["begin_invocation", "finish_invocation"])
def test_audit_storage_error_returns_no_trace_or_exception_details(
    db: Database, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    """The protocol error still redacts private driver messages when auditing itself fails."""
    persisted = _session(db, "local-fixture")
    marker = "generated-private-driver-detail"

    def fail(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError(marker)

    monkeypatch.setattr("datakeel.mcp.local_tools." + operation, fail)

    async def scenario() -> None:
        async with Client(create_server(db), mode="legacy") as client:
            response = await client.call_tool_mcp(_TOOL, {"conversation_id": persisted.id})
            assert response.is_error
            assert marker not in response.model_dump_json()
            outcome = ToolOutcome.model_validate(response.structured_content)
            assert outcome.status == "FAILED"
            assert not outcome.content.root

    asyncio.run(scenario())
