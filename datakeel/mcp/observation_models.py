# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Bounded read contracts for plan and workflow observation."""

from datetime import datetime

from pydantic import Field

from datakeel.actions.models import ActionImpact, PlanStatus, RunStatus
from datakeel.core.models import BoundaryModel
from datakeel.core.workflow_models import StepStatus, WorkflowStatus
from datakeel.workflows.models import WorkflowInput


class ObservationParams(BoundaryModel):
    """Optionally narrow an observation to a dataset."""

    dataset_id: str | None = Field(default=None, min_length=1, max_length=128)


class PendingPlansParams(ObservationParams):
    """Page active approval requests without exporting frozen manifests."""

    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


class PlanStatusParams(ObservationParams):
    """Read one exact plan and its durable execution state."""

    plan_id: str = Field(min_length=1, max_length=128)


class WorkflowRunParams(ObservationParams):
    """Read one run's status without granting start or resume capabilities."""

    run_id: str = Field(min_length=1, max_length=128)


class RunStatusView(BoundaryModel):
    """Expose execution progress without receipts containing arbitrary source data."""

    id: str
    status: RunStatus
    task_id: str | None
    completed_at: datetime | None


class PlanStatusView(BoundaryModel):
    """Describe approval and execution separately, retaining the human-review digest."""

    plan_id: str
    action_type: str
    status: PlanStatus
    plan_digest: str
    requires_approval: bool
    expires_at: datetime
    expired: bool
    impact: ActionImpact
    runs: tuple[RunStatusView, ...] = ()


class PendingPlansView(BoundaryModel):
    """Bound an ordered page of active human approval requests."""

    plans: tuple[PlanStatusView, ...]
    total: int
    offset: int
    limit: int


class WorkflowSummary(BoundaryModel):
    """Publish a checked playbook's input contract without executing it."""

    id: str
    name: str
    description: str
    inputs: dict[str, WorkflowInput]


class WorkflowsView(BoundaryModel):
    """List checked workflow declarations available for human initiation."""

    workflows: tuple[WorkflowSummary, ...]


class StepStatusView(BoundaryModel):
    """Observe step progress without exporting unbounded inputs or outputs."""

    id: str
    type: str
    status: StepStatus
    plan_id: str | None


class WorkflowStatusView(BoundaryModel):
    """Read a durable timeline while omitting source-bearing step payloads."""

    run_id: str
    workflow_id: str
    status: WorkflowStatus
    pending_plan_id: str | None
    steps: tuple[StepStatusView, ...]
    created_at: datetime
    updated_at: datetime
