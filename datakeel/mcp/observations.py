# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Observe existing typed application services without approval or execution authority."""

from datakeel.actions.models import ActionPlan
from datakeel.actions.references import plan_refs
from datakeel.actions.service import get_plan, list_approvals, list_runs
from datakeel.core.data_asset_models import AccessContext
from datakeel.core.errors import AuthorizationError, NotFoundError
from datakeel.core.models import AssetRef, BoundaryModel, JsonDocument, utcnow
from datakeel.mcp.observation_models import (
    ObservationParams,
    PendingPlansParams,
    PendingPlansView,
    PlanStatusParams,
    PlanStatusView,
    RunStatusView,
    StepStatusView,
    WorkflowRunParams,
    WorkflowStatusView,
    WorkflowSummary,
    WorkflowsView,
)
from datakeel.ontology.tool_models import ToolCallContext, ToolOutcome
from datakeel.ontology.tool_refs import extract_refs
from datakeel.storage.data_asset_access import require_access
from datakeel.storage.database import Database
from datakeel.storage.identity_sessions import require_session_actor
from datakeel.storage.workflow_store import get_run
from datakeel.workflows.loader import list_workflows

OBSERVATION_MODELS: dict[str, type[BoundaryModel]] = {
    "get_plan_status": PlanStatusParams,
    "list_pending_plans": PendingPlansParams,
    "list_workflows": ObservationParams,
    "get_workflow_run": WorkflowRunParams,
}


def plan_in_dataset(plan: ActionPlan, dataset_id: str | None) -> bool:
    """Require an explicit frozen target; an empty/global selection proves no dataset scope."""
    if dataset_id is None:
        return True
    refs = extract_refs(plan.canonical_params)
    targets = {ref.asset_id for ref in refs if ref.asset_type == "dataset"}
    if plan.manifest.query.dataset_id:
        targets.add(plan.manifest.query.dataset_id)
    return targets == {dataset_id}


def _plan_view(plan: ActionPlan) -> PlanStatusView:
    return PlanStatusView(
        plan_id=plan.id,
        action_type=plan.action_type,
        status=plan.status,
        plan_digest=plan.plan_digest,
        requires_approval=plan.requires_approval,
        expires_at=plan.expires_at,
        expired=plan.expires_at <= utcnow(),
        impact=plan.impact,
    )


def pending_plans(
    db: Database, params: PendingPlansParams, access: AccessContext
) -> PendingPlansView:
    """Read currently authorized, unexpired pending approvals with stable pagination."""
    plans = [
        plan
        for plan in list_approvals(db, access=access)
        if plan.expires_at > utcnow() and plan_in_dataset(plan, params.dataset_id)
    ]
    plans.sort(key=lambda plan: (plan.created_at, plan.id))
    return PendingPlansView(
        plans=tuple(
            _plan_view(plan) for plan in plans[params.offset : params.offset + params.limit]
        ),
        total=len(plans),
        offset=params.offset,
        limit=params.limit,
    )


def workflow_listing(dataset_id: str | None = None) -> WorkflowsView:
    """Offer only dataset-input playbooks when the gateway is dataset-scoped."""
    return WorkflowsView(
        workflows=tuple(
            WorkflowSummary(
                id=item.id, name=item.name, description=item.description, inputs=item.inputs
            )
            for item in list_workflows()
            if dataset_id is None or "dataset_id" in item.inputs
        )
    )


def _status(db: Database, params: PlanStatusParams, access: AccessContext) -> ToolOutcome:
    plan = get_plan(db, params.plan_id, access=access)
    if not plan_in_dataset(plan, params.dataset_id):
        msg = "Plan is outside the gateway dataset scope"
        raise AuthorizationError(msg)
    runs = tuple(
        RunStatusView(
            id=run.id, status=run.status, task_id=run.task_id, completed_at=run.completed_at
        )
        for run in list_runs(db, access=access)
        if run.plan_id == plan.id
    )
    view = _plan_view(plan).model_copy(update={"runs": runs})
    return ToolOutcome(
        name="get_plan_status",
        status="SUCCEEDED",
        content=JsonDocument.model_validate(view.model_dump(mode="json")),
        asset_refs=plan_refs(plan),
    )


def _workflow(db: Database, params: WorkflowRunParams, access: AccessContext) -> WorkflowStatusView:
    require_session_actor(db, params.run_id, access.actor)
    run = get_run(db, params.run_id)
    if params.dataset_id is not None and run.inputs.root.get("dataset_id") != params.dataset_id:
        msg = "Workflow run is outside the gateway dataset scope"
        raise AuthorizationError(msg)
    require_access(db, tuple(extract_refs(run.model_dump(mode="json"))), access)
    identifiers = {step.plan_id for step in run.steps if step.plan_id}
    if run.pending_plan_id is not None:
        identifiers.add(run.pending_plan_id)
    for identifier in identifiers:
        plan = get_plan(db, identifier, access=access)
        if not plan_in_dataset(plan, params.dataset_id):
            msg = "Workflow plan is outside the gateway dataset scope"
            raise AuthorizationError(msg)
    return WorkflowStatusView(
        run_id=run.id,
        workflow_id=run.workflow_id,
        status=run.status,
        pending_plan_id=run.pending_plan_id,
        created_at=run.created_at,
        updated_at=run.updated_at,
        steps=tuple(
            StepStatusView(id=step.id, type=step.type, status=step.status, plan_id=step.plan_id)
            for step in run.steps
        ),
    )


def invoke_observation(
    db: Database, name: str, arguments: JsonDocument, context: ToolCallContext
) -> ToolOutcome:
    """Validate read models inside the local dispatcher's durable audit span."""
    access = AccessContext(actor=context.actor, entry="mcp", scope="query")
    view: BoundaryModel
    if name == "get_plan_status":
        return _status(db, PlanStatusParams.model_validate(arguments.root), access)
    if name == "list_pending_plans":
        view = pending_plans(db, PendingPlansParams.model_validate(arguments.root), access)
    elif name == "get_workflow_run":
        view = _workflow(db, WorkflowRunParams.model_validate(arguments.root), access)
    elif name == "list_workflows":
        view = workflow_listing(ObservationParams.model_validate(arguments.root).dataset_id)
    else:
        msg = f"Unknown observation tool: {name}"
        raise NotFoundError(msg)
    refs = [
        AssetRef(asset_id=value)
        for value in [arguments.root.get("dataset_id")]
        if isinstance(value, str)
    ]
    if isinstance(view, PendingPlansView):
        refs.extend(
            AssetRef(asset_type="action_plan", asset_id=plan.plan_id) for plan in view.plans
        )
    if isinstance(view, WorkflowStatusView):
        refs.append(AssetRef(asset_type="workflow_run", asset_id=view.run_id))
    return ToolOutcome(
        name=name,
        status="SUCCEEDED",
        asset_refs=refs,
        content=JsonDocument.model_validate(view.model_dump(mode="json")),
    )
