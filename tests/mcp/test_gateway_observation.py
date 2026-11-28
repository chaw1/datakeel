# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Read-only MCP polls track human plan decisions and persisted workflow timelines."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client

from datakeel.actions.models import ActionContext, ApprovalDecision, ExecuteRequest
from datakeel.actions.service import approve_plan, execute_plan, get_plan, list_runs, prepare_action
from datakeel.core.models import JsonDocument, utcnow
from datakeel.core.workflow_models import WorkflowCreation, WorkflowStart, WorkflowStep
from datakeel.mcp import create_server
from datakeel.mcp.observation_models import PendingPlansView, PlanStatusView, WorkflowStatusView
from datakeel.mcp.options import GatewayOptions
from datakeel.ontology.tool_models import ToolOutcome
from datakeel.storage.identity_sessions import bind_session_actor
from datakeel.storage.tool_invocations import list_invocations
from datakeel.storage.workflow_store import create_run, get_run, set_status
from datakeel.workflows.loader import get_workflow

if TYPE_CHECKING:
    from datakeel.actions.models import ActionPlan
    from datakeel.core.workflow_models import WorkflowRun
    from datakeel.datasets.views import DatasetView
    from datakeel.storage.database import Database


def _prepare(db: Database, dataset_id: str) -> ActionPlan:
    return prepare_action(
        db, "delete_files", JsonDocument({"selection": {"dataset_id": dataset_id}}), ActionContext()
    )


async def _call(client: Client, name: str, arguments: JsonDocument) -> ToolOutcome:
    response = await client.call_tool(name, arguments.root, raise_on_error=False)
    return ToolOutcome.model_validate(response.structured_content)


def test_plan_poll_observes_prepared_approved_and_executed_without_authority(
    db: Database, dataset: DatasetView
) -> None:
    """An external observer sees the execution receipt status after an explicit human action."""
    plan = _prepare(db, dataset.id)

    async def scenario() -> None:
        async with Client(
            create_server(db, GatewayOptions(profile="readonly")), mode="legacy"
        ) as client:
            first = await _call(client, "get_plan_status", JsonDocument({"plan_id": plan.id}))
            view = PlanStatusView.model_validate(first.content.root)
            assert view.status == "PREPARED"
            assert view.plan_digest == plan.plan_digest
            assert view.runs == ()
            approve_plan(db, plan.id, ApprovalDecision(approve=True, plan_digest=plan.plan_digest))
            approved = await _call(client, "get_plan_status", JsonDocument({"plan_id": plan.id}))
            assert approved.content.root["status"] == "APPROVED"
            assert list_runs(db) == []
            execute_plan(db, plan.id, ExecuteRequest(plan_digest=plan.plan_digest))
            final = await _call(client, "get_plan_status", JsonDocument({"plan_id": plan.id}))
            completed = PlanStatusView.model_validate(final.content.root)
            assert completed.status == "EXECUTED"
            assert completed.runs[0].status == "SUCCEEDED"
            assert "canonical_params" not in final.content.root
            assert "manifest" not in final.content.root

    asyncio.run(scenario())
    assert len(list_invocations(db)) == 3
    assert all(item.status == "SUCCEEDED" for item in list_invocations(db))
    assert all(item.asset_refs for item in list_invocations(db))


def test_pending_plans_paginate_active_requests_and_observe_rejection(
    db: Database, dataset: DatasetView, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pending excludes rejected and expired requests while status retains their distinction."""
    plans = [_prepare(db, dataset.id) for _ in range(2)]

    async def scenario() -> None:
        async with Client(create_server(db), mode="legacy") as client:
            page = await _call(
                client, "list_pending_plans", JsonDocument({"limit": 1, "offset": 1})
            )
            listing = PendingPlansView.model_validate(page.content.root)
            assert listing.total == 2
            assert len(listing.plans) == 1
            assert listing.plans[0].plan_id == plans[1].id
            approve_plan(
                db, plans[0].id, ApprovalDecision(approve=False, plan_digest=plans[0].plan_digest)
            )
            rejected = await _call(
                client, "get_plan_status", JsonDocument({"plan_id": plans[0].id})
            )
            assert rejected.content.root["status"] == "REJECTED"
            monkeypatch.setattr(
                "datakeel.mcp.observations.utcnow", lambda: utcnow() + timedelta(hours=2)
            )
            expired = await _call(client, "get_plan_status", JsonDocument({"plan_id": plans[1].id}))
            assert expired.content.root["expired"] is True
            pending = await _call(client, "list_pending_plans", JsonDocument({}))
            assert pending.content.root["total"] == 0

    asyncio.run(scenario())
    assert list_runs(db) == []


def _workflow(db: Database, dataset_id: str, *, actor: str = "local") -> WorkflowRun:
    definition = get_workflow("dataset-health")
    run, _ = create_run(
        db,
        WorkflowCreation(
            workflow_id=definition.id,
            definition=JsonDocument.model_validate(definition.model_dump(mode="json")),
            request=WorkflowStart(
                inputs=JsonDocument({"dataset_id": dataset_id}), idempotency_key=actor
            ),
            steps=[WorkflowStep(id=step.id, type=step.type) for step in definition.steps],
        ),
    )
    bind_session_actor(db, run.id, actor)
    return run


def test_workflow_poll_reads_status_and_never_resumes_paused_run(
    db: Database, dataset: DatasetView
) -> None:
    """Polling exposes durable step states without granting execution authority."""
    run = _workflow(db, dataset.id)
    plan = _prepare(db, dataset.id)
    set_status(db, run.id, "PAUSED", plan_id=plan.id)

    async def scenario() -> None:
        async with Client(
            create_server(db, GatewayOptions(dataset_id=dataset.id)), mode="legacy"
        ) as client:
            result = await _call(client, "get_workflow_run", JsonDocument({"run_id": run.id}))
            view = WorkflowStatusView.model_validate(result.content.root)
            assert view.status == "PAUSED"
            assert view.pending_plan_id == plan.id
            assert len(view.steps) == len(run.steps)
            assert "inputs" not in result.content.root
            refused = await _call(client, "resume_workflow", JsonDocument({"run_id": run.id}))
            assert refused.status == "FAILED"
            listing = await _call(client, "list_workflows", JsonDocument({}))
            assert "dataset-health" in str(listing.content.root)

    asyncio.run(scenario())
    assert get_run(db, run.id).status == "PAUSED"
    assert get_plan(db, plan.id).status == "PREPARED"
    assert list_runs(db) == []
    assert all(item.completed_at for item in list_invocations(db))


@pytest.mark.parametrize("target", ["foreign-plan", "foreign-dataset", "foreign-actor", "missing"])
def test_observation_rejects_cross_scope_ownership_and_missing_ids(
    db: Database, dataset: DatasetView, target: str
) -> None:
    """An observer cannot borrow another dataset or server-selected workflow owner."""
    plan = _prepare(db, dataset.id)
    run = _workflow(db, dataset.id, actor="other" if target == "foreign-actor" else "local")
    options = GatewayOptions(
        dataset_id="other"
        if target.startswith("foreign-") and target != "foreign-actor"
        else dataset.id
    )
    name = "get_plan_status" if target == "foreign-plan" else "get_workflow_run"
    arguments = JsonDocument(
        {"plan_id": plan.id}
        if target == "foreign-plan"
        else {"run_id": "missing" if target == "missing" else run.id}
    )

    async def scenario() -> None:
        async with Client(create_server(db, options), mode="legacy") as client:
            result = await _call(client, name, arguments)
            assert result.status == "FAILED"
            assert result.invocation_id

    asyncio.run(scenario())
    assert list_invocations(db)[0].status == "FAILED"


def test_observation_rechecks_revoked_source_grants_and_pending_visibility(db: Database) -> None:
    """Revoked plans disappear from pending and fail subsequent individual polls."""
    from tests.assets.action_helpers import seed_action_source, source_params  # noqa: PLC0415
    from tests.assets.entry_helpers import grant, revoke  # noqa: PLC0415

    source = seed_action_source(db)
    grant_id = grant(db, source.asset, "valid", "query")
    assert grant_id is not None
    plan = prepare_action(db, "delete_files", source_params(source))
    revoke(db, grant_id)

    async def scenario() -> None:
        async with Client(create_server(db), mode="legacy") as client:
            result = await _call(client, "get_plan_status", JsonDocument({"plan_id": plan.id}))
            assert result.status == "FAILED"
            assert source.marker not in result.model_dump_json()
            pending = await _call(client, "list_pending_plans", JsonDocument({}))
            assert pending.content.root["total"] == 0
            assert source.marker not in pending.model_dump_json()

    asyncio.run(scenario())
    assert [item.status for item in list_invocations(db)] == ["FAILED", "SUCCEEDED"]
