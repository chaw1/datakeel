# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Dispatch controlled tools while preserving transcript and event contracts."""

from collections.abc import Callable, Generator, Sequence
from concurrent.futures import Future
from contextlib import contextmanager
from logging import getLogger

from pydantic import ValidationError as ModelValidationError

from datakeel.actions.models import ActionPlan
from datakeel.actions.policy import digest
from datakeel.actions.selection_parameters import SelectionParams
from datakeel.agent.confirm import execute_reversible
from datakeel.agent.guards import PING_WINDOW, REPEAT_LIMIT, LoopGuard
from datakeel.agent.models import AgentEvent
from datakeel.agent.tools import ToolCatalog
from datakeel.core.agent_models import ChatMessage, Conversation, ConversationCreate, ToolCall
from datakeel.core.data_asset_models import AccessContext
from datakeel.core.errors import AuthorizationError
from datakeel.core.flow_policy_models import PolicySnapshot
from datakeel.core.models import AssetRef, JsonDocument
from datakeel.dataset_store.dataset_service import get_dataset
from datakeel.dataset_store.object_queries import evaluate
from datakeel.flow_security.catalog import ScopedCatalog
from datakeel.flow_security.dispatch_guard import FILE_WRITES, DispatchGuard, StrictTask
from datakeel.ontology import tool_batch as reads
from datakeel.ontology.models import FrozenManifest
from datakeel.ontology.tool_models import ToolCallContext, ToolOutcome
from datakeel.storage import conversation_store as memory
from datakeel.storage.data_asset_access import require_access
from datakeel.storage.database import Database
from datakeel.storage.identity_sessions import bind_session_actor, session_actor
from datakeel.storage.tool_invocations import invocation_identity, replay_invocation


def create_strict_conversation(
    db: Database, config: ConversationCreate, policy: PolicySnapshot, *, actor: str
) -> StrictTask:
    """Enroll a new task from trusted configuration after validating its workspace and owner."""
    task = StrictTask(policy, actor=actor, dataset_id=config.dataset_id)
    get_dataset(db, policy.dataset_id)
    _require_workspace(db, policy.dataset_id, actor)
    bind_session_actor(db, task.id, actor)
    memory.store(db, Conversation(id=task.id, config=config))
    getLogger("datakeel.flow_security").info("Enrolled %s policy=%s", task.id, policy.digest)
    return task


def _require_workspace(db: Database, dataset_id: str, actor: str) -> None:
    access = AccessContext(actor=actor, entry="agent", scope="query")
    require_access(db, (AssetRef(asset_id=dataset_id),), access, record=False)


def _denied(call: ToolCall, reason: str) -> ToolOutcome:
    return ToolOutcome(name=call.name, status="FAILED", error=reason)


def _targets(
    scope: DispatchGuard, call: ToolCall, manifest: FrozenManifest, *, bound: bool = True
) -> str | None:
    objects = ((o.asset_ref, o.revision, o.properties.get("dataset_id")) for o in manifest.objects)
    selection = SelectionParams.model_validate(call.arguments.root).selection
    return scope.manifest_denial(call, objects, bound=bound and manifest.query == selection)


def _prepared_denial(scope: DispatchGuard, call: ToolCall, plan: ActionPlan) -> str | None:
    try:
        canonical = SelectionParams.model_validate(plan.canonical_params).selection
    except ModelValidationError:
        return "flow_manifest"
    bound = (
        plan.actor == scope.actor
        and plan.session_id == scope.session_id
        and plan.action_type == call.name
        and not plan.requires_approval
        and plan.manifest.query == canonical
    )
    return _targets(scope, call, plan.manifest, bound=bound)


def _preflight(
    db: Database, call: ToolCall, ctx: ToolCallContext, scope: DispatchGuard
) -> str | None:
    if (ctx.actor, ctx.session_id) != (scope.actor, scope.session_id) or scope.dataset_id is None:
        return "flow_binding"
    try:
        _require_workspace(db, scope.dataset_id, ctx.actor)
        if call.name in FILE_WRITES:
            previous = replay_invocation(
                db,
                invocation_identity(ctx.session_id, call.id),
                call.name,
                digest(call.arguments.root),
            )
            if previous is not None:
                return _prepared_denial(scope, call, previous.plan) if previous.plan else None
            query = SelectionParams.model_validate(call.arguments.root).selection
            return _targets(scope, call, evaluate(db, query))
    except (AuthorizationError, ModelValidationError):
        return "flow_scope"
    return None


class ToolDispatcher:
    """Keep tool effects independent of the framework scheduler."""

    def __init__(self, db: Database, conversation_id: str, token: str, guard: LoopGuard) -> None:
        """Attach the response lease and already restored progress counters."""
        self.db, self.conversation_id, self.token, self.guard = db, conversation_id, token, guard
        catalog = ToolCatalog(memory.get(db, conversation_id))
        actor = session_actor(db, conversation_id)
        self.scope = DispatchGuard(catalog.conversation, actor)
        self.catalog = (
            ScopedCatalog(catalog, self.scope, _preflight, _denied)
            if self.scope.strict
            else catalog
        )
        self.context = ToolCallContext(
            actor=actor, agent_id="datakeel-agent", session_id=conversation_id
        )
        self._futures = dict[str, Future[ToolOutcome]]()

    @contextmanager
    def parallel_reads(self, calls: Sequence[ToolCall]) -> Generator[list[ToolCall]]:
        """Run only a guard-safe read prefix and join workers before leaving the turn."""
        db, catalog, ctx = self.db, self.catalog, self.context
        batch = []
        if reads.can_parallelize(sqlite=db.sqlite, database=db.engine.url.database):
            visible = {tool.name for tool in catalog.core} | catalog.loaded.keys()
            state = reads.ParallelPlanInput.from_guard(
                self.guard, REPEAT_LIMIT, PING_WINDOW, catalog.conversation.allowed_tools, visible
            )
            batch = reads.plan_parallel_prefix(calls, state)
            if self.scope.strict and any(self.scope.denial(call) for call in batch):
                batch = []
        with reads.parallel_read_futures(
            batch, lambda c: catalog.invoke(db, c, ctx)
        ) as self._futures:
            try:
                yield batch
            finally:
                self._futures.clear()

    def dispatch(
        self,
        call: ToolCall,
        *,
        dry_run: bool,
        local: Callable[[ToolCall], ToolOutcome] | None = None,
    ) -> tuple[list[AgentEvent], str | None]:
        """Apply the existing guard, tool policy and automatic reversible action behavior."""
        if reason := self.scope.denial(call):
            return self._reject(call, reason)
        if reason := self.guard.observe_call(call):
            outcome = ToolOutcome(name=call.name, status="FAILED", error=reason)
            self.tool_message(call, outcome)
            return [AgentEvent(event="tool_result", outcome=outcome)], reason
        future = self._futures.pop(call.id, None)
        outcome = (
            future.result() if future else self.catalog.invoke(self.db, call, self.context, local)
        )
        if self.scope.strict and outcome.error and outcome.error.startswith("flow_"):
            return self._reject(call, outcome.error)
        events = [AgentEvent(event="tool_result", outcome=outcome)]
        reason = self.guard.observe_outcome(outcome)
        if outcome.plan is not None:
            with self.scope.effect_lock():
                if self.scope.strict:
                    plan = outcome.plan
                    if reason := _prepared_denial(self.scope, call, plan):
                        return self._reject(call, reason)
                executed = execute_reversible(self.db, outcome, self.context, dry_run=dry_run)
            events.append(AgentEvent(event="plan", outcome=outcome))
            if executed is not None:
                events.append(AgentEvent(event="receipt", outcome=executed))
                outcome = outcome.model_copy(update={"run": executed.run, "error": executed.error})
                if executed.status == "FAILED":
                    reason = "execution_failed"
            elif outcome.plan.requires_approval or dry_run:
                reason = "dry_run" if dry_run else "approval_required"
        self.tool_message(call, outcome)
        return events, reason

    def _reject(self, call: ToolCall, reason: str) -> tuple[list[AgentEvent], str]:
        outcome = _denied(call, reason)
        if any(call.id == c.id for m in self.catalog.conversation.messages for c in m.tool_calls):
            self.tool_message(call, outcome)
        return [AgentEvent(event="tool_result", outcome=outcome)], reason

    def tool_message(self, call: ToolCall, outcome: ToolOutcome) -> None:
        """Close an assistant call once, including after a node is replayed."""
        messages = memory.get(self.db, self.conversation_id).messages
        last_call = max(
            (i for i, item in enumerate(messages) if any(c.id == call.id for c in item.tool_calls)),
            default=-1,
        )
        if any(item.tool_call_id == call.id for item in messages[last_call + 1 :]):
            return
        if outcome.plan is not None or outcome.run is not None:
            outcome = outcome.model_copy(update={"content": JsonDocument({})})
        message = ChatMessage(
            role="tool", content=outcome.model_dump_json(), tool_call_id=call.id, name=call.name
        )
        memory.append(self.db, self.conversation_id, self.token, message=message)
