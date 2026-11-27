# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Synchronous checkpointed graph scheduling for the existing controlled Agent behavior."""

from collections.abc import Iterator
from operator import attrgetter
from typing import TYPE_CHECKING, cast

import httpx
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import JsonValue
from pydantic import ValidationError as ModelValidationError

from datakeel.agent.delegation_executor import DelegationExecutor
from datakeel.agent.dispatch import ToolDispatcher
from datakeel.agent.guards import PING_WINDOW, REPEAT_LIMIT, LoopGuard
from datakeel.agent.metering import ModelMeter
from datakeel.agent.models import AgentEvent, stopped_event
from datakeel.agent.recovery import execute_approved
from datakeel.core.agent_models import (
    ChatMessage,
    ModelRequest,
    ModelResponse,
    Provider,
    RejectReplanInput,
    ResumeInput,
    ToolCall,
)
from datakeel.core.canary import CanaryStreamBuffer, response_leaks
from datakeel.core.errors import BudgetError, ConflictError, DatakeelError, ValidationError
from datakeel.core.models import new_id
from datakeel.core.runtime_models import GraphState
from datakeel.delegation.parallel import ParallelDelegationInput
from datakeel.delegation.policy import ancestor_leak, conversation_canaries
from datakeel.ontology.functions import PARAMETER_MODELS
from datakeel.ontology.tool_models import ToolOutcome
from datakeel.runtime import DURABILITY
from datakeel.runtime.chat import complete
from datakeel.runtime.saver import SQLAlchemySaver
from datakeel.runtime.tracing import tracing_disabled
from datakeel.storage import conversation_store as memory
from datakeel.storage.conversation_authorization import (
    authorize_rejected_replan,
    authorize_resume,
    record_audit,
)
from datakeel.storage.conversation_secrets import get_canary
from datakeel.storage.database import Database

if TYPE_CHECKING:
    from langchain_core.runnables import RunnableConfig


def approval_gate(state: GraphState) -> dict[str, str]:
    """Pause only; replaying this node never performs business work or grants authority."""
    interrupt(state.plan_id)
    return {}


class AgentGraph:
    """Bind ephemeral response dependencies to a graph with durable primitive execution state."""

    def __init__(
        self, db: Database, conversation_id: str, token: str, provider: Provider | None
    ) -> None:
        """Keep the response token on this ephemeral instance, outside config and metadata."""
        self.db, self.conversation_id = db, conversation_id
        self.token, self.provider = token, provider
        self.guard = LoopGuard()
        self.workflow_confirmation_required = False
        self.conversation = memory.get(db, conversation_id)
        self.maximum = self.conversation.config.max_turns
        self.saver = SQLAlchemySaver(db)
        self.config: RunnableConfig = {
            "configurable": {"thread_id": conversation_id},
            "recursion_limit": self.maximum * 3 + 20,
        }
        builder = StateGraph(GraphState)
        builder.add_node("model", self._model_node)
        builder.add_node("tools", self._tools_node)
        builder.add_node("approval_gate", approval_gate)
        builder.add_node("execute", self._execute)
        builder.add_edge(START, "model")
        for node in ("model", "tools"):
            builder.add_conditional_edges(node, attrgetter("next_node"))
        builder.add_edge("approval_gate", "execute")
        builder.add_conditional_edges("execute", attrgetter("next_node"))
        self.graph = builder.compile(checkpointer=self.saver)

    def invalidate(self) -> None:
        """Discard an accepted new message's old pause before provider setup can fail."""
        pending = self.pending_plan()
        if pending:
            record_audit(
                self.db, self.conversation_id, pending, "INTERRUPT_INVALIDATED", "new_message"
            )
        self.saver.delete_thread(self.conversation_id)

    def run(self) -> Iterator[AgentEvent]:
        """Start a fresh user response while retaining all authoritative business history."""
        self.invalidate()
        return self._stream(cast("GraphState", GraphState().model_dump()))

    def pending_plan(self) -> str:
        """Read a suspended gate or an interrupted execution following an authorized gate."""
        snapshot = self.graph.get_state(self.config)
        if not set(snapshot.next).intersection({"approval_gate", "execute"}):
            return ""
        return GraphState.model_validate(snapshot.values).plan_id

    def used_memories(self) -> list[str]:
        """Project only identities of memories actually sent in this response's model calls."""
        snapshot = self.graph.get_state(self.config)
        return GraphState.model_validate(snapshot.values).used_memory_ids

    def resume(self, request: ResumeInput) -> Iterator[AgentEvent]:
        """Check real approval immediately, before lazy execution or provider construction."""
        authorize_resume(self.db, self.conversation_id, request.plan_id, self.pending_plan())
        snapshot = self.graph.get_state(self.config)
        plan_id = request.plan_id
        values = {item.id: plan_id for item in snapshot.interrupts if item.value == plan_id}
        command: Command[str] | None = Command(resume=values) if values else None
        return self._stream(command)

    def replan_rejected(self, request: RejectReplanInput) -> Iterator[AgentEvent]:
        """Close the rejected exchange with DB feedback and discard only its checkpoint."""
        _, reason = authorize_rejected_replan(
            self.db, self.conversation_id, request.plan_id, self.pending_plan()
        )
        state = GraphState.model_validate(self.graph.get_state(self.config).values)
        call = ToolCall.model_validate_json(state.pending_call)
        messages = memory.get(self.db, self.conversation_id).messages
        if any(message.tool_call_id == call.id for message in messages):
            # Prepared outcomes already close calls; feedback needs its own complete pair.
            call = call.model_copy(update={"id": new_id()})
            memory.append(
                self.db,
                self.conversation_id,
                self.token,
                message=ChatMessage(role="assistant", tool_calls=[call]),
            )
        outcome = ToolOutcome(name=call.name, status="FAILED", error=f"approval_rejected: {reason}")
        memory.append(
            self.db,
            self.conversation_id,
            self.token,
            message=ChatMessage(
                role="tool", name=call.name, tool_call_id=call.id, content=outcome.model_dump_json()
            ),
        )
        text = (
            f"Replan rejected plan {request.plan_id}. Authoritative rejection reason: {reason}. "
            f"Additional user guidance: {request.guidance}"
        )
        memory.append(
            self.db,
            self.conversation_id,
            self.token,
            message=ChatMessage(role="user", content=text),
        )
        record_audit(self.db, self.conversation_id, request.plan_id, "REJECTED_REPLAN", reason)
        self.saver.delete_thread(self.conversation_id)
        return self._stream(cast("GraphState", GraphState().model_dump()))

    def _stream(self, value: GraphState | Command[str] | None) -> Iterator[AgentEvent]:
        emitted_ids: set[str] = set()
        with tracing_disabled():
            for mode, update in self.graph.stream(
                value, self.config, stream_mode=["updates", "custom"], durability=DURABILITY
            ):
                items = (
                    [AgentEvent.model_validate(update)]
                    if mode == "custom"
                    else [
                        AgentEvent.model_validate_json(event)
                        for node in cast("dict[str, object]", update).values()
                        if isinstance(node, dict)
                        for event in cast("dict[str, list[str]]", node).get("events", [])
                    ]
                )
                for item in items:
                    if item.id not in emitted_ids:
                        emitted_ids.add(item.id)
                        yield self._stamp(item)
            if self.graph.get_state(self.config).interrupts:
                yield self._stamp(stopped_event("approval_required"))

    def _stamp(self, event: AgentEvent) -> AgentEvent:
        if event.agent_path != "main":
            return event
        return event.model_copy(
            update={
                "agent_path": self.conversation.agent_path,
                "agent_name": self.conversation.agent_name,
                "conversation_id": self.conversation_id,
            }
        )

    def _emit(self, event: AgentEvent) -> None:
        get_stream_writer()(self._stamp(event))

    def _complete(self, request: ModelRequest) -> ModelResponse:
        canaries = conversation_canaries(self.db, self.conversation)
        buffer = CanaryStreamBuffer(canaries)

        def delta(chunk: str) -> None:
            if safe := buffer.push(chunk):
                self._emit(AgentEvent(event="text_delta", text=safe))

        try:
            response = complete(cast("Provider", self.provider), request, on_text_delta=delta)
        except DatakeelError:
            if buffer.emitted:
                self._emit(AgentEvent(event="text_delta", text=""))
            raise
        if not any(response_leaks(c, response) for c in canaries) and (tail := buffer.finish()):
            self._emit(AgentEvent(event="text_delta", text=tail))
        return response

    def _execute(self, state: GraphState) -> dict[str, JsonValue]:
        dispatcher = ToolDispatcher(self.db, self.conversation_id, self.token, self.guard)
        call = ToolCall.model_validate_json(state.pending_call)
        recorded = dispatcher.catalog.invoke(self.db, call, dispatcher.context)
        if recorded.plan is None or recorded.plan.id != state.plan_id:
            msg = "Paused tool outcome no longer matches the approved plan"
            raise ConflictError(msg)
        outcome = execute_approved(self.db, state.plan_id)
        event = AgentEvent(event="receipt", outcome=outcome).model_dump_json()
        state = state.model_copy(update={"events": [event]})
        self.guard.restore(state.guard)
        if outcome.status == "FAILED":
            return self._stop(state, "execution_failed").model_dump(mode="json")
        return self._continue(state).model_dump(mode="json")

    def _model(self, state: GraphState) -> GraphState:
        if self.provider is None:
            msg = "A configured provider is required to execute a model node"
            raise ValidationError(msg)
        state = state.model_copy(update={"events": []})
        self.guard.restore(state.guard)
        meter = ModelMeter(self.db, self.conversation_id, self.token, self.provider)
        try:
            response = meter.complete(
                self._complete,
                has_plan=state.response_has_plan,
                has_tool_result=state.response_has_tool_result,
            )
        except BudgetError:
            return self._stop(state.remember(meter.used_memory_ids), "budget_exceeded")
        except (DatakeelError, httpx.HTTPError, ModelValidationError, ValueError) as error:
            return self._stop(
                state.remember(meter.used_memory_ids), "provider_error", type(error).__name__
            )
        state = state.remember(meter.used_memory_ids)
        if response_leaks(get_canary(self.db, self.conversation_id), response) or ancestor_leak(
            self.db, self.conversation, response
        ):
            record_audit(self.db, self.conversation_id, "", "CANARY_LEAK", "model_output")
            return self._stop(state, "canary_leak")
        message = ChatMessage(
            role="assistant", content=response.content, tool_calls=response.tool_calls
        )
        memory.append(self.db, self.conversation_id, self.token, message=message)
        events = [AgentEvent(event="text", text=response.content)] if response.content else []
        state = state.model_copy(
            update={
                "turn": state.turn + 1,
                "calls": [call.model_dump_json() for call in response.tool_calls],
                "events": [event.model_dump_json() for event in events],
                "next_node": "tools" if response.tool_calls else END,
            }
        )
        if not response.content and not response.tool_calls:
            reason = self.guard.observe_empty()
            return self._stop(state, reason) if reason else self._continue(state)
        return state

    def _delegation_state(self, dispatcher: ToolDispatcher) -> ParallelDelegationInput:
        visible = {tool.name for tool in dispatcher.catalog.core} | dispatcher.catalog.loaded.keys()
        return ParallelDelegationInput(
            parent=self.conversation,
            parallel_safe=getattr(self.provider, "parallel_safe", False) is True,
            sqlite=self.db.sqlite,
            database=self.db.engine.url.database,
            delegate_visible=not self.workflow_confirmation_required
            and "delegate_agent" in visible,
            calls_count=dict(self.guard.calls),
            failures=dict(self.guard.failures),
            history=self.guard.history,
            last_result=self.guard.last_result,
            no_progress=self.guard.no_progress,
            repeat_limit=REPEAT_LIMIT,
            ping_window=PING_WINDOW,
        )

    def _tools(self, state: GraphState) -> GraphState:
        self.guard.restore(state.guard)
        dispatcher = ToolDispatcher(self.db, self.conversation_id, self.token, self.guard)
        writer = get_stream_writer()
        db, parent, provider = self.db, self.conversation, self.provider
        delegated = DelegationExecutor(
            db, parent, provider, AgentGraph, lambda event: writer(self._stamp(event))
        )
        dry_run = memory.get(self.db, self.conversation_id).config.dry_run
        calls = [ToolCall.model_validate_json(item) for item in state.calls]
        reason, pending_call = None, ""
        results: list[AgentEvent] = []
        with (
            dispatcher.parallel_reads(calls) as reads,
            delegated.parallel_delegations(calls, self._delegation_state(dispatcher)) as fanout,
        ):
            parallel = reads or fanout
            events = [AgentEvent(event="tool_call", call=call) for call in parallel]
            for event in events:
                self._emit(event)
            for index, call in enumerate(calls):
                if index >= len(parallel):
                    events.append(AgentEvent(event="tool_call", call=call))
                    self._emit(events[-1])
                results, reason = self._dispatch_tool(dispatcher, call, delegated, dry_run=dry_run)
                reason = delegated.stop_reason or reason
                for event in [*delegated.drain(), *results]:
                    events.append(event)
                    self._emit(event)
                if reason and index + 1 >= len(fanout):
                    pending_call = call.model_dump_json()
                    for pending in calls[index + 1 :]:
                        dispatcher.tool_message(
                            pending, ToolOutcome(name=pending.name, status="FAILED", error=reason)
                        )
                    break
        kinds = {event.event for event in events}
        state = state.model_copy(
            update={
                "events": [event.model_dump_json() for event in events],
                "response_has_plan": state.response_has_plan or "plan" in kinds,
                "response_has_tool_result": state.response_has_tool_result
                or "tool_result" in kinds,
            }
        )
        if reason == "approval_required":
            plan = next(e.outcome.plan for e in results if e.event == "plan" and e.outcome)
            return state.model_copy(
                update={
                    "plan_id": plan.id if plan else "",
                    "pending_call": pending_call,
                    "guard": self.guard.snapshot(),
                    "next_node": "approval_gate",
                }
            )
        return self._stop(state, reason) if reason else self._continue(state)

    def _dispatch_tool(
        self,
        dispatcher: ToolDispatcher,
        call: ToolCall,
        delegated: DelegationExecutor,
        *,
        dry_run: bool,
    ) -> tuple[list[AgentEvent], str | None]:
        reads = {*PARAMETER_MODELS, "tool_search"}
        if self.workflow_confirmation_required and call.name not in reads:
            reason = "workflow_confirmation_required"
            outcome = ToolOutcome(name=call.name, status="FAILED", error=reason)
            dispatcher.tool_message(call, outcome)
            return [AgentEvent(event="tool_result", outcome=outcome)], reason
        delegated.wait(call)
        return dispatcher.dispatch(call, dry_run=dry_run, local=delegated.invoke)

    def _continue(self, state: GraphState) -> GraphState:
        if state.turn >= self.maximum:
            return self._stop(state, "max_turns")
        return state.model_copy(update={"next_node": "model", "guard": self.guard.snapshot()})

    def _model_node(self, state: GraphState) -> dict[str, JsonValue]:
        return self._model(state).model_dump(mode="json")

    def _tools_node(self, state: GraphState) -> dict[str, JsonValue]:
        result = self._tools(state)
        events = map(AgentEvent.model_validate_json, result.events)
        identifiers = [identifier for event in events for identifier in event.used_memory_ids]
        return result.remember(identifiers).model_dump(mode="json")

    def _stop(self, state: GraphState, reason: str, detail: str = "") -> GraphState:
        events = [*state.events, stopped_event(reason, detail).model_dump_json()]
        return state.model_copy(
            update={"events": events, "guard": self.guard.snapshot(), "next_node": END}
        )
