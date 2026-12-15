# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""MCP schemas, prepare-only semantics, and rejected calls share the domain audit path."""

import asyncio
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client, Context
from jsonschema import Draft202012Validator
from mcp_types import Implementation, JSONRPCResponse, Tool

from datakeel.actions.models import ApprovalDecision, ExecuteRequest
from datakeel.actions.parameters import PARAMETER_TYPES
from datakeel.actions.service import approve_plan, execute_plan, get_plan, list_runs
from datakeel.core.models import JsonDocument
from datakeel.dataset_store.object_queries import evaluate
from datakeel.datasets.views import DatasetView
from datakeel.mcp import create_server
from datakeel.mcp.catalog import tool_definitions
from datakeel.mcp.dispatch import caller_context
from datakeel.mcp.local_tools import LOCAL_TOOL_NAMES, READ_ONLY_LOCAL_TOOLS
from datakeel.ontology import tooling
from datakeel.ontology.functions import PARAMETER_MODELS
from datakeel.ontology.models import ObjectSet
from datakeel.ontology.tool_models import ToolCallContext, ToolOutcome
from datakeel.storage.database import Database
from datakeel.storage.tool_invocations import list_invocations

if TYPE_CHECKING:
    from pydantic import JsonValue


async def call(client: Client, name: str, arguments: JsonDocument) -> ToolOutcome:
    """Decode the structured result even for declared tool failures."""
    response = await client.call_tool(name, arguments.root, raise_on_error=False)
    result = ToolOutcome.model_validate(response.structured_content)
    assert response.is_error == (result.status == "FAILED")
    return result


def _assert_annotations(tool: Tool) -> None:
    assert tool.annotations is not None
    assert tool.annotations.open_world_hint is False
    assert tool.annotations.destructive_hint is False
    read_only = tool.name in PARAMETER_MODELS or tool.name in READ_ONLY_LOCAL_TOOLS
    assert tool.annotations.read_only_hint is read_only
    assert tool.annotations.idempotent_hint is read_only


def test_server_when_initialized_lists_registered_valid_model_generated_tools(db: Database) -> None:
    """Expose exact argument contracts and structured outcomes through a real MCP handshake."""

    async def scenario() -> None:
        async with Client(create_server(db), mode="legacy") as client:
            assert client.initialize_result is not None
            assert client.initialize_result.server_info.name == "Datakeel"
            listed = await client.list_tools()
        expected = {item.name: item for item in tool_definitions()}
        assert len(listed) == len(expected) == 116
        assert {"annotation_precedents", "production_precedents"} <= set(expected)
        assert {"inspect_image_samples", "inspect_image_crops"} <= {tool.name for tool in listed}
        assert {"training_distribution", "training_leakage"} <= {tool.name for tool in listed}
        training = next(tool for tool in listed if tool.name == "get_training_quality")
        assert training.annotations is not None
        assert training.annotations.read_only_hint is True
        assert training.annotations.idempotent_hint is True
        assert training.input_schema["required"] == ["dataset_id"]
        assert "version_id" in training.input_schema["properties"]
        save = next(tool for tool in listed if tool.name == "save_revision")
        schema_text = str(save.input_schema)
        assert "keypoints" in schema_text
        assert "AnnotationSkeleton" in schema_text
        assert {
            "query_kg",
            "explain_relation",
            "run_kg_extraction",
            "submit_custom_operator",
            "publish_release",
            "clean_training_data",
            "create_data_asset",
            "update_data_asset",
            "publish_data_asset",
            "withdraw_data_asset",
            "decide_asset_application",
            "revoke_asset_grant",
            "query_standard_coverage",
            "list_standard_usage",
            "import_standards",
            "update_standard",
            "update_code_list",
            "confirm_standard_mapping",
            "rollback_standards",
            "list_quality_rules",
            "get_table_quality",
            "create_quality_rule",
        } <= set(expected)
        assert "confirm_metric_draft" in expected
        assert {"annotation_quality", "annotation_acceptance"} <= set(expected)
        assert {"generate_datasheet", "publish_datasheet"} <= set(expected)
        for tool in listed:
            Draft202012Validator.check_schema(tool.input_schema)
            assert tool.output_schema is not None
            Draft202012Validator.check_schema(tool.output_schema)
            assert tool.input_schema["title"] == expected[tool.name].parameters.root["title"]
            assert tool.input_schema["additionalProperties"] is False
            _assert_annotations(tool)
        assert list_invocations(db) == []

    asyncio.run(scenario())


def test_tool_listing_paginates_complete_schemas_below_sse_event_limit(db: Database) -> None:
    """Keep each real protocol response within default SSE limits without dropping tools."""

    async def scenario() -> None:
        expected = {item.name for item in tool_definitions()}
        names: list[str] = []
        cursors: set[str] = set()
        async with Client(create_server(db), mode="legacy") as client:
            page = await client.list_tools_mcp()
            assert page.next_cursor is not None
            while True:
                response = JSONRPCResponse(
                    jsonrpc="2.0",
                    id=1,
                    result=page.model_dump(mode="json", by_alias=True, exclude_none=True),
                )
                encoded = response.model_dump_json(by_alias=True, exclude_none=True).encode()
                assert len(encoded) < 1024 * 1024
                names.extend(tool.name for tool in page.tools)
                if page.next_cursor is None:
                    break
                assert page.next_cursor not in cursors
                cursors.add(page.next_cursor)
                page = await client.list_tools_mcp(cursor=page.next_cursor)
            assert len(names) == len(set(names))
            assert set(names) == expected
            assert {tool.name for tool in await client.list_tools()} == expected

    asyncio.run(scenario())


def test_server_exposes_no_approval_or_execution_tool_and_refuses_them(
    db: Database, dataset: DatasetView
) -> None:
    """Approval and execution belong to a person on the Web UI or CLI, never to an MCP host."""
    names = {item.name for item in tool_definitions()}
    assert names.isdisjoint(tooling.CONTROL_TOOLS)
    assert names == set(PARAMETER_MODELS) | set(PARAMETER_TYPES) | LOCAL_TOOL_NAMES
    selection = JsonDocument({"selection": {"dataset_id": dataset.id, "quality_max": 0}})

    async def scenario() -> tuple[ToolOutcome, ToolOutcome, ToolOutcome]:
        async with Client(create_server(db), mode="legacy") as client:
            listed = await client.list_tools()
            assert all(
                tool.annotations is not None and tool.annotations.destructive_hint is False
                for tool in listed
            )
            prepared = await call(client, "delete_files", selection)
            assert prepared.plan is not None
            arguments = {"plan_id": prepared.plan.id, "plan_digest": prepared.plan.plan_digest}
            approved = await call(
                client, "approve_plan", JsonDocument({**arguments, "approve": True})
            )
            executed = await call(client, "execute_plan", JsonDocument(arguments))
            return prepared, approved, executed

    prepared, approved, executed = asyncio.run(scenario())
    assert prepared.plan is not None
    for outcome in (approved, executed):
        assert outcome.status == "FAILED"
        assert "Web UI or CLI" in (outcome.error or "")
    direct_args = {"plan_id": prepared.plan.id, "plan_digest": prepared.plan.plan_digest}
    direct_caller = ToolCallContext(agent_id="mcp")
    for control_name, payload in (
        ("approve_plan", JsonDocument({**direct_args, "approve": True})),
        ("execute_plan", JsonDocument(direct_args)),
    ):
        direct = tooling.invoke_tool(db, control_name, payload, direct_caller, entry="mcp")
        assert direct.status == "FAILED"
        assert "Web UI or CLI" in (direct.error or "")
    assert get_plan(db, prepared.plan.id).status == "PREPARED"
    assert list_runs(db) == []
    assert len(evaluate(db, ObjectSet(dataset_id=dataset.id)).objects) == 2
    statuses = {item.name: item.status for item in list_invocations(db)}
    assert statuses["approve_plan"] == statuses["execute_plan"] == "FAILED"
    decision = ApprovalDecision(
        plan_digest=prepared.plan.plan_digest, approve=True, reason="checked"
    )
    assert approve_plan(db, prepared.plan.id, decision).status == "APPROVED"
    request = ExecuteRequest(plan_digest=prepared.plan.plan_digest)
    assert execute_plan(db, prepared.plan.id, request).status == "SUCCEEDED"
    assert len(evaluate(db, ObjectSet(dataset_id=dataset.id)).objects) == 1


@pytest.mark.parametrize(
    "action",
    [
        "quarantine_files",
        "unquarantine_files",
        "create_version_from_selection",
        "run_pipeline",
        "save_metadata",
        "delete_files",
        "export_dataset",
    ],
)
def test_action_when_called_only_prepares_an_attributed_plan(
    db: Database, dataset: DatasetView, action: str
) -> None:
    """All seven tools expose real plans while leaving execution to the explicit control."""
    params: dict[str, JsonValue] = {"selection": {"dataset_id": dataset.id}}
    if action in {"run_pipeline", "save_metadata", "export_dataset"}:
        params = {"dataset_id": dataset.id}
    if action == "save_metadata":
        params.update({"values": {"name": "Proposed name"}, "reason": "Fixture decision"})

    async def scenario() -> ToolOutcome:
        async with Client(
            create_server(db),
            mode="legacy",
            client_info=Implementation(name="fixture-client", version="1"),
        ) as client:
            return await call(client, action, JsonDocument(params))

    result = asyncio.run(scenario())
    assert result.status == "SUCCEEDED"
    assert result.plan is not None
    assert result.plan.action_type == action
    assert result.plan.status == "PREPARED"
    assert result.plan.agent_id == "fixture-client"
    assert result.plan.session_id
    assert result.requires_approval == (action in {"delete_files", "export_dataset"})
    assert result.asset_refs
    assert list_runs(db) == []
    assert len(evaluate(db, ObjectSet(dataset_id=dataset.id)).objects) == 2
    invocation = list_invocations(db)[0]
    assert invocation.actor == "local"
    assert invocation.agent_id == result.plan.agent_id
    assert invocation.session_id == result.plan.session_id


@pytest.mark.parametrize(
    ("name", "arguments"),
    [("unknown", {}), ("get_quality", {"extra": 1}), ("list_datasets", {"limit": 0})],
)
def test_tool_when_name_or_schema_invalid_records_failure_before_responding(
    db: Database, name: str, arguments: dict[str, int]
) -> None:
    """Protocol validation cannot hide rejected requests from durable invocation history."""

    async def scenario() -> ToolOutcome:
        async with Client(create_server(db), mode="legacy") as client:
            return await call(client, name, JsonDocument(arguments))

    outcome = asyncio.run(scenario())
    assert outcome.status == "FAILED"
    assert outcome.error
    invocation = list_invocations(db)[0]
    assert invocation.id == outcome.invocation_id
    assert invocation.name == name
    assert invocation.status == "FAILED"
    assert invocation.session_id
    assert invocation.arguments_digest
    assert invocation.argument_keys == sorted(arguments)
    assert invocation.completed_at is not None


def test_tool_when_unexpected_failure_occurs_retains_audit_and_protocol_error(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unexpected domain failures are rethrown after audit instead of becoming success."""

    def fail(*_args: object, **_kwargs: object) -> ToolOutcome:
        msg = "fixture storage failure"
        raise RuntimeError(msg)

    monkeypatch.setattr(tooling, "invoke_function", fail)

    async def scenario() -> None:
        async with Client(create_server(db), mode="legacy") as client:
            response = await client.call_tool("list_datasets", {}, raise_on_error=False)
            assert response.is_error

    asyncio.run(scenario())
    assert list_invocations(db)[0].status == "FAILED"
    assert "fixture storage failure" in (list_invocations(db)[0].error or "")


def test_caller_when_no_protocol_session_is_available_uses_local_attribution(db: Database) -> None:
    """Allow direct SDK administration without inventing a client or session identity."""

    async def scenario() -> None:
        async with Context(fastmcp=create_server(db)) as context:
            caller = caller_context(context)
            assert caller.actor == "local"
            assert caller.agent_id == "mcp"
            assert caller.session_id is None

    asyncio.run(scenario())
