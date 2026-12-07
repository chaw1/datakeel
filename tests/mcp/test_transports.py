# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Real subprocess pipes and loopback SSE both enforce identical audited controls."""

import asyncio
from pathlib import Path

import pytest
from mcp_types import TextResourceContents, Tool

from datakeel.actions.models import ApprovalDecision, ExecuteRequest
from datakeel.actions.service import approve_plan, execute_plan
from datakeel.core.models import JsonDocument
from datakeel.dataset_store.dataset_service import import_paths
from datakeel.datasets.views import DatasetView
from datakeel.ontology.tool_models import ToolOutcome
from datakeel.persistence import migrate
from datakeel.storage.database import Database
from datakeel.storage.tool_invocations import list_invocations
from tests.mcp.transport_fixtures import HttpMode, ProtocolClient, loopback_client, stdio_client


async def _call(client: ProtocolClient, name: str, arguments: JsonDocument) -> ToolOutcome:
    response = await client.call_tool(name, arguments.root, raise_on_error=False)
    result = ToolOutcome.model_validate(response.structured_content)
    assert response.is_error == (result.status == "FAILED")
    return result


def _assert_training_quality_tool(tools: list[Tool]) -> None:
    training = next(tool for tool in tools if tool.name == "get_training_quality")
    assert training.annotations is not None
    assert training.annotations.read_only_hint is True
    assert training.input_schema["required"] == ["dataset_id"]
    assert "version_id" in training.input_schema["properties"]


async def _exercise(client: ProtocolClient, db: Database, dataset_id: str) -> None:
    assert client.initialize_result is not None
    assert client.initialize_result.protocol_version == "2025-11-25"
    tools = await client.list_tools()
    assert len(tools) == 114
    assert {"inspect_image_samples", "inspect_image_crops"} <= {tool.name for tool in tools}
    _assert_training_quality_tool(tools)
    assert {
        "query_kg",
        "explain_relation",
        "run_kg_extraction",
        "submit_custom_operator",
        "publish_release",
        "training_distribution",
        "training_leakage",
        "clean_training_data",
    } <= {tool.name for tool in tools}
    assert {"list_quality_rules", "get_table_quality", "create_quality_rule"} <= {
        tool.name for tool in tools
    }
    assert {"annotation_quality", "annotation_acceptance"} <= {tool.name for tool in tools}
    read = await _call(client, "list_datasets", JsonDocument({}))
    assert dataset_id in {item.asset_id for item in read.asset_refs}
    selection = JsonDocument({"selection": {"dataset_id": dataset_id, "quality_max": 0}})
    prepared = await _call(client, "delete_files", selection)
    assert prepared.plan is not None
    assert prepared.requires_approval
    await _check_gateway(client, dataset_id, prepared.plan.id)
    query = JsonDocument({"dataset_id": dataset_id, "quality_max": 0})
    before = await _call(client, "search_files", query)
    assert sum(item.asset_type == "file" for item in before.asset_refs) == 1
    assert {"approve_plan", "execute_plan"}.isdisjoint(tool.name for tool in tools)
    arguments = JsonDocument(
        {"plan_id": prepared.plan.id, "plan_digest": prepared.plan.plan_digest}
    )
    refused = await _call(client, "approve_plan", JsonDocument({**arguments.root, "approve": True}))
    assert refused.status == "FAILED"
    assert "Web UI or CLI" in (refused.error or "")
    assert (await _call(client, "execute_plan", arguments)).status == "FAILED"
    assert sum(item.asset_type == "file" for item in before.asset_refs) == 1
    # A person approves and executes on the Web UI (recorded as local); the client only prepared.
    decision = ApprovalDecision(
        plan_digest=prepared.plan.plan_digest, approve=True, reason="checked"
    )
    assert approve_plan(db, prepared.plan.id, decision).status == "APPROVED"
    executed = execute_plan(
        db,
        prepared.plan.id,
        ExecuteRequest(plan_digest=prepared.plan.plan_digest),
    )
    assert executed.status == "SUCCEEDED"
    assert executed.receipt is not None
    assert executed.receipt.outputs
    assert "agent:protocol-fixture/session:" in executed.receipt.on_behalf_of
    after = await _call(client, "search_files", query)
    assert all(item.asset_type != "file" for item in after.asset_refs)
    invalid = await _call(client, "get_quality", JsonDocument({"unexpected": 1}))
    assert invalid.status == "FAILED"
    unknown = await _call(client, "not_registered", JsonDocument({"dataset_id": dataset_id}))
    assert unknown.status == "FAILED"


async def _check_gateway(client: ProtocolClient, dataset_id: str, plan_id: str) -> None:
    status = await _call(client, "get_plan_status", JsonDocument({"plan_id": plan_id}))
    assert status.content.root["status"] == "PREPARED"
    assert JsonDocument.model_validate(status.content.root["impact"]).root["object_count"] == 1
    pending = await _call(client, "list_pending_plans", JsonDocument({}))
    assert pending.content.root["total"] == 1
    workflows = await _call(client, "list_workflows", JsonDocument({}))
    assert workflows.status == "SUCCEEDED"
    resources = await client.read_resource(f"datakeel://datasets/{dataset_id}/summary")
    assert isinstance(resources[0], TextResourceContents)
    assert dataset_id in resources[0].text
    prompt = await client.get_prompt("audit-dataset-delivery", {"dataset_id": dataset_id})
    assert prompt.messages


def _assert_audit(db: Database) -> None:
    invocations = list_invocations(db)
    assert len(invocations) == 11
    assert [
        item.status for item in invocations if item.name in {"approve_plan", "execute_plan"}
    ] == [
        "FAILED",
        "FAILED",
    ]
    assert all(item.actor == "local" for item in invocations)
    assert all(item.agent_id == "protocol-fixture" for item in invocations)
    assert len({item.session_id for item in invocations}) == 1
    assert invocations[0].session_id
    assert invocations[0].asset_refs
    assert all(item.completed_at and item.elapsed_ms >= 0 for item in invocations)
    assert [item.status for item in invocations[-2:]] == ["FAILED", "FAILED"]


def test_stdio_when_cli_subprocess_connects_controls_and_audits_real_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Spawn the public CLI and share only a fresh local SQLite database with the client."""
    home = tmp_path / "home"
    monkeypatch.setenv("DATAKEEL_HOME", str(home))
    database_url = f"sqlite:///{tmp_path / 'stdio.db'}"
    db = Database(database_url)
    migrate(db)
    empty = tmp_path / "empty.txt"
    empty.write_text("")
    dataset = import_paths(db, "stdio-fixture", [empty])

    async def scenario() -> None:
        async with stdio_client(tmp_path, database_url) as client:
            await _exercise(client, db, dataset.id)

    try:
        asyncio.run(scenario())
        _assert_audit(db)
    finally:
        db.engine.dispose()


@pytest.mark.parametrize("transport_name", ["sse", "streamable-http"])
def test_http_when_loopback_client_connects_controls_and_audits_real_calls(
    db: Database, dataset: DatasetView, transport_name: HttpMode
) -> None:
    """Handshake across an actual loopback socket and verify the shared database audit."""

    async def scenario() -> None:
        async with loopback_client(db, transport_name) as client:
            await _exercise(client, db, dataset.id)

    asyncio.run(scenario())
    _assert_audit(db)
