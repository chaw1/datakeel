# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Concurrent workflow reads preserve context, ordering, policy and durable audit identity."""

from __future__ import annotations

from contextvars import ContextVar
from threading import Barrier, Event
from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError as ModelValidationError

from datakeel.core.errors import ExecutionError, ValidationError
from datakeel.core.models import JsonDocument, utcnow
from datakeel.core.workflow_models import WorkflowRun, WorkflowStart
from datakeel.ontology.tool_models import ToolOutcome
from datakeel.routing.intent import keyword_route
from datakeel.runtime.workflow_service import start_workflow
from datakeel.storage.identity_sessions import bind_session_actor
from datakeel.storage.tool_invocations import list_invocations
from datakeel.workflows.execution import execute_parallel_tools
from datakeel.workflows.loader import get_workflow, list_workflows
from datakeel.workflows.models import ParallelToolCall, ParallelToolsStep
from datakeel.workflows.resolver import lookup
from datakeel.workflows.validation import validate_definition
from tests.workflows.test_definitions import definition, output

if TYPE_CHECKING:
    from pydantic import JsonValue

    from datakeel.datasets.views import DatasetView
    from datakeel.ontology.tool_models import ToolCallContext
    from datakeel.storage.database import Database


def audit() -> ParallelToolsStep:
    """Read the real contract's first step so execution tests cover the shipped declaration."""
    step = get_workflow("release-readiness").steps[0]
    assert isinstance(step, ParallelToolsStep)
    return step


def run_fixture() -> WorkflowRun:
    """Supply an immutable run with only the declared input available to branch arguments."""
    return WorkflowRun(
        id="parallel-test",
        workflow_id="release-readiness",
        status="RUNNING",
        inputs=JsonDocument({"dataset_id": "generated-dataset"}),
        steps=[],
        created_at=utcnow(),
        updated_at=utcnow(),
    )


def test_concurrent_reads_keep_context_and_declared_order(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A barrier proves overlap while a delayed first branch proves declaration-ordered output."""
    actor = ContextVar[str]("parallel-test-actor")
    context_state = actor.set("request-context")
    barrier, report_finished = Barrier(3, timeout=10), Event()
    run = run_fixture()
    bind_session_actor(db, run.id, "workflow-owner")

    def invoke(
        _db: Database, name: str, arguments: JsonDocument, context: ToolCallContext, *, call_id: str
    ) -> ToolOutcome:
        assert actor.get() == "request-context"
        assert context.actor == "workflow-owner"
        assert context.session_id == run.id
        assert arguments.root == {"dataset_id": "generated-dataset"}
        assert (
            call_id
            == "audit."
            + {"get_quality": "quality", "get_report": "report", "query_evidence": "evidence"}[name]
        )
        barrier.wait()
        if name == "get_report":
            report_finished.set()
        if name == "get_quality":
            assert report_finished.wait(timeout=10)
        actor.set("branch-local")
        return ToolOutcome(
            name=name, status="SUCCEEDED", content=JsonDocument({"data": {"tool": name}})
        )

    monkeypatch.setattr("datakeel.workflows.execution.invoke_tool", invoke)
    monkeypatch.setenv("DATAKEEL_DELEGATION_MAX_PARALLEL", "3")
    try:
        result = execute_parallel_tools(db, run, audit())
        assert actor.get() == "request-context"
    finally:
        actor.reset(context_state)
    assert list(result.root) == ["quality", "report", "evidence"]
    assert lookup(result.root, "quality.data.tool") == "get_quality"


def test_parallel_reads_collect_all_failed_keys_and_error_details(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Failed outcomes and unexpected branch exceptions both become one located execution error."""

    def invoke(_db: Database, name: str, *_args: object, **_kwargs: object) -> ToolOutcome:
        if name == "get_report":
            return ToolOutcome(name=name, status="FAILED", error="report denied")
        if name == "query_evidence":
            message = "evidence unavailable"
            raise KeyError(message)
        return ToolOutcome(name=name, status="SUCCEEDED")

    monkeypatch.setattr("datakeel.workflows.execution.invoke_tool", invoke)
    with pytest.raises(ExecutionError, match=r"report: report denied.*evidence:.*unavailable"):
        execute_parallel_tools(db, run_fixture(), audit())


@pytest.mark.parametrize(
    "name", ["delete_files", "quarantine_files", "approve_plan", "execute_plan", "invented"]
)
def test_parallel_tools_rejects_every_non_read_function(name: str) -> None:
    """Writes and control tools are all outside the read registry."""
    step = audit().model_copy(
        update={"calls": [ParallelToolCall(key="unsafe", tool=name, arguments=JsonDocument({}))]}
    )
    errors = validate_definition(
        definition([step.model_dump(mode="json"), output()]).model_copy(update={"entry": "audit"})
    )
    assert any("read-only function" in error for error in errors)


def test_parallel_tools_rejects_duplicate_keys_and_runtime_bypass(db: Database) -> None:
    """A direct executor call also checks policy before any worker can dispatch a tool."""
    step = audit().model_copy(update={"calls": [audit().calls[0], audit().calls[0]]})
    errors = validate_definition(
        get_workflow("release-readiness").model_copy(update={"steps": [step]})
    )
    assert any("duplicate key" in error for error in errors)
    with pytest.raises(ValidationError, match="duplicate key"):
        execute_parallel_tools(db, run_fixture(), step)
    unsafe = step.model_copy(
        update={
            "calls": [
                ParallelToolCall(key="write", tool="quarantine_files", arguments=JsonDocument({}))
            ]
        }
    )
    with pytest.raises(ValidationError, match="read-only function"):
        execute_parallel_tools(db, run_fixture(), unsafe)


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({}, "arguments.dataset_id: Field required"),
        ({"dataset_id": "x", "extra": True}, "arguments.extra"),
        ({"dataset_id": "${inputs.missing}"}, "unknown input: missing"),
        ({"dataset_id": "${steps.audit.quality.data.total}"}, "earlier step on every path"),
    ],
)
def test_parallel_arguments_share_schema_and_dominator_checks(
    arguments: dict[str, JsonValue], message: str
) -> None:
    """Each branch receives the same static schema and reference checks as a serial tool."""
    call = ParallelToolCall(key="quality", tool="get_quality", arguments=JsonDocument(arguments))
    step = audit().model_copy(update={"calls": [call]})
    workflow = get_workflow("release-readiness").model_copy(update={"steps": [step]})
    assert any(message in error for error in validate_definition(workflow))


@pytest.mark.parametrize(
    "reference", ["missing.data.total", "quality.data.unknown", "quality.unknown"]
)
def test_downstream_parallel_output_references_validate_keys_and_fields(reference: str) -> None:
    """Known output schemas still reject misspelled nested fields behind a branch key."""
    workflow = definition(
        [audit().model_dump(mode="json"), output("${steps.audit." + reference + "}")]
    ).model_copy(update={"entry": "audit"})
    workflow = workflow.model_copy(
        update={"steps": [audit().model_copy(update={"next": "last"}), workflow.steps[1]]}
    )
    assert any("unknown output reference" in error for error in validate_definition(workflow))


@pytest.mark.parametrize("count", [0, 9])
def test_parallel_tools_bounds_call_count(count: int) -> None:
    """Declarative batches cannot be empty or exceed eight registered reads."""
    with pytest.raises(ModelValidationError):
        ParallelToolsStep(
            id="audit", type="parallel_tools", calls=[audit().calls[0]] * count, next="done"
        )


def test_single_worker_keeps_independent_context_copies(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The configured one-worker cap serializes calls without leaking one branch's context."""
    marker = ContextVar("parallel-isolation", default="parent")
    calls: list[str] = []

    def invoke(_db: Database, name: str, *_args: object, **_kwargs: object) -> ToolOutcome:
        assert marker.get() == "parent"
        marker.set(name)
        calls.append(name)
        return ToolOutcome(name=name, status="SUCCEEDED")

    monkeypatch.setenv("DATAKEEL_DELEGATION_MAX_PARALLEL", "1")
    monkeypatch.setattr("datakeel.workflows.execution.invoke_tool", invoke)
    execute_parallel_tools(db, run_fixture(), audit())
    assert calls == [call.tool for call in audit().calls]
    assert marker.get() == "parent"


def test_release_readiness_executes_real_tools_and_replays_without_new_audit(
    db: Database, dataset: DatasetView
) -> None:
    """Run real adapters against generated data and durable local facts."""
    request = WorkflowStart(
        inputs=JsonDocument({"dataset_id": dataset.id}), idempotency_key="readiness"
    )
    events = list(start_workflow(db, "release-readiness", request))
    run = events[-1].run
    assert run.status == "SUCCEEDED", run.error
    result = next(
        step.output for step in run.steps if step.type == "output" and step.status == "SUCCEEDED"
    )
    total = lookup(result, "total")
    assert isinstance(total, int | float)
    assert lookup(result, "conclusion") == (
        "ready_for_release" if total >= 80 else "blocked_quality_threshold"
    )
    assert isinstance(lookup(result, "report"), str)
    assert lookup(result, "evidence_total") == 0
    invocations = list_invocations(db, run.id)
    assert sorted(item.name for item in invocations) == [
        "get_quality",
        "get_report",
        "query_evidence",
    ]
    assert list(start_workflow(db, "release-readiness", request))[-1].run == run
    assert list_invocations(db, run.id) == invocations


@pytest.mark.parametrize("total", [79, 80])
def test_release_readiness_routes_both_threshold_outcomes(
    db: Database, dataset: DatasetView, monkeypatch: pytest.MonkeyPatch, total: int
) -> None:
    """Exercise the exact boundary with deterministic tool payloads through the real graph."""

    def invoke(_db: Database, name: str, *_args: object, **_kwargs: object) -> ToolOutcome:
        data = {"body": "Generated report"} if name == "get_report" else {"total": total}
        return ToolOutcome(name=name, status="SUCCEEDED", content=JsonDocument({"data": data}))

    monkeypatch.setattr("datakeel.workflows.execution.invoke_tool", invoke)
    run = list(
        start_workflow(
            db,
            "release-readiness",
            WorkflowStart(
                inputs=JsonDocument({"dataset_id": dataset.id}), idempotency_key="threshold"
            ),
        )
    )[-1].run
    assert run.status == "SUCCEEDED"
    terminal = next(
        step for step in run.steps if step.type == "output" and step.status == "SUCCEEDED"
    )
    assert terminal.id == ("ready" if total >= 80 else "blocked")


@pytest.mark.parametrize(
    "text", ["运行发布就绪检查", "Run release readiness", "Perform delivery readiness"]
)
def test_release_routing_uses_only_the_explicit_readiness_intent(text: str) -> None:
    """The new intent routes directly without general health, cleanup or metric vocabulary."""
    route = keyword_route(text, list_workflows())
    assert (route.workflow_id, route.branch) == ("release-readiness", "keyword")
