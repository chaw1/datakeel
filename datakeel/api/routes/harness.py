# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Persisted model traces, immutable price accounting, and tool invocation audit."""

from typing import Annotated, Literal

from fastapi import APIRouter, Query

from datakeel.api.dependencies import DatabaseDependency
from datakeel.core.harness_eval import EvalReport, EvalRunDiff
from datakeel.core.harness_models import AgentOpsSummary, BudgetAccount, CostSummary, ModelCallTrace
from datakeel.harness import service
from datakeel.ontology.tool_models import ToolInvocation
from datakeel.storage.harness_evaluations import get_evaluation, list_evaluations
from datakeel.storage.harness_ops import diff_evaluations, summarize_agent_ops
from datakeel.storage.tool_invocations import list_invocations

router = APIRouter(prefix="/api/harness", tags=["harness"])


@router.get("/traces")
def traces(db: DatabaseDependency, conversation_id: str | None = None) -> list[ModelCallTrace]:
    """Read one persisted row for every attempted provider call."""
    return service.list_traces(db, conversation_id)


@router.get("/costs")
def costs(
    db: DatabaseDependency, group_by: Literal["conversation", "day", "model"] = "conversation"
) -> list[CostSummary]:
    """Group recorded costs without repricing historical calls."""
    return service.summarize_costs(db, group_by)


@router.get("/budgets")
def budgets(db: DatabaseDependency) -> list[BudgetAccount]:
    """Inspect durable used and reserved session/day limits."""
    return service.list_accounts(db)


@router.get("/invocations")
def invocations(db: DatabaseDependency, session_id: str | None = None) -> list[ToolInvocation]:
    """Inspect summaries and extracted asset identities without duplicating payloads."""
    return list_invocations(db, session_id)


@router.get("/evaluations")
def evaluations(
    db: DatabaseDependency,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[EvalReport]:
    """Read newest retained golden reports with a bounded history window."""
    return list_evaluations(db, limit=limit)


@router.get("/evaluations/{evaluation_id}/diff")
def evaluation_diff(
    db: DatabaseDependency,
    evaluation_id: str,
    against: str | None = None,
) -> EvalRunDiff:
    """Compare an explicit baseline or the report's stored predecessor."""
    current = get_evaluation(db, evaluation_id)
    previous_id = against if against is not None else current.previous_id
    previous = get_evaluation(db, previous_id) if previous_id is not None else None
    return diff_evaluations(current, previous)


@router.get("/ops")
def agent_ops(db: DatabaseDependency, conversation_id: str | None = None) -> AgentOpsSummary:
    """Read cache efficiency, recorded guard stops and tool reliability."""
    return summarize_agent_ops(db, conversation_id)
