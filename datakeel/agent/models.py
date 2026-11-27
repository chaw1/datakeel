# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Typed conversation views and server-sent events for the public Agent API."""

from datetime import datetime
from typing import Literal

from pydantic import Field

from datakeel.actions.models import ActionPlan
from datakeel.core.agent_models import ChatMessage, ConversationCreate, ToolCall
from datakeel.core.intent_models import IntentResult
from datakeel.core.models import BoundaryModel, new_id
from datakeel.core.routing_models import ModelRouteDecision, RouteDecision
from datakeel.ontology.tool_models import ToolOutcome

TRANSIENT_EVENTS = frozenset({"text_delta", "planner_stage"})


class AgentEvent(BoundaryModel):
    """Carry an authoritative observation or a transient live text delta."""

    id: str = Field(default_factory=new_id)
    event: Literal[
        "text",
        "text_delta",
        "planner_stage",
        "tool_call",
        "tool_result",
        "plan",
        "receipt",
        "stopped",
        "done",
        "route",
        "intent",
    ]
    stage: Literal["context", "parse", "resolve", "validate", "plan", "ready"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    text: str | None = None
    call: ToolCall | None = None
    outcome: ToolOutcome | None = None
    stop_reason: str | None = None
    route: RouteDecision | None = None
    model_routes: list[ModelRouteDecision] = Field(default_factory=list[ModelRouteDecision])
    agent_path: str = "main"
    agent_name: str = "main"
    conversation_id: str | None = None
    tokens: int = Field(default=0, ge=0)
    used_memory_ids: list[str] = Field(default_factory=list[str])
    intent: IntentResult | None = None


class ConversationView(BoundaryModel):
    """Expose complete memory with current approval and execution card state."""

    id: str
    actor: Literal["local"] = "local"
    config: ConversationCreate
    created_at: datetime
    messages: list[ChatMessage]
    events: list[AgentEvent]
    turns: int
    rejection_reasons: dict[str, str] = Field(
        default_factory=dict[str, str], exclude_if=lambda value: not value
    )
    pending_plans: list[ActionPlan] = Field(default_factory=list[ActionPlan])


def stopped_event(reason: str, detail: str = "") -> AgentEvent:
    """Construct the established stop notification without runtime framework dependencies."""
    text = f"Stopped: {reason}. {detail}".strip()
    return AgentEvent(event="stopped", stop_reason=reason, text=text)
