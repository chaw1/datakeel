# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Portable conversation and model-provider boundaries without runtime dependencies."""

from datetime import datetime
from typing import Literal, Protocol, Self

from pydantic import ConfigDict, Field, model_validator

from datakeel.core.harness_models import BudgetLimits, TokenUsage
from datakeel.core.intent_models import PageContext
from datakeel.core.models import AssetRef, BoundaryModel, JsonDocument, new_id, utcnow
from datakeel.core.vision_models import MAX_IMAGES, ImageBlock


class ToolCall(BoundaryModel):
    """One model-requested invocation with its protocol correlation identifier."""

    id: str = Field(default_factory=new_id)
    name: str
    arguments: JsonDocument = Field(default_factory=lambda: JsonDocument({}))


class ToolDefinition(BoundaryModel):
    """A discoverable, validated function declaration."""

    name: str
    description: str
    parameters: JsonDocument


class ChatMessage(BoundaryModel):
    """Persist text and complete tool exchanges without truncating history."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list[ToolCall])
    tool_call_id: str | None = None
    name: str | None = None
    images: tuple[ImageBlock, ...] = Field(
        default_factory=tuple, max_length=MAX_IMAGES, exclude_if=lambda value: not value, repr=False
    )

    @model_validator(mode="after")
    def visual_role(self) -> Self:
        """Keep visual evidence in explicit user turns supported by every chat adapter."""
        if self.images and self.role != "user":
            msg = "Visual evidence requires a user message"
            raise ValueError(msg)
        return self


class ContextSegment(BoundaryModel):
    """An ordered context component with explicit token accounting."""

    name: str
    kind: Literal["stable", "volatile"]
    text: str
    tokens: int = Field(ge=0)


class ModelRequest(BoundaryModel):
    """Provider-neutral model input including complete context accounting."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    model: str
    messages: list[ChatMessage]
    tools: list[ToolDefinition]
    segments: list[ContextSegment]
    max_output_tokens: int = Field(default=1024, ge=1)
    agent_name: str = "main"
    agent_path: str = "main"
    # Planners that must return one JSON object ask for steady, JSON-only answers.
    temperature: float | None = Field(default=None, ge=0, le=2)
    json_output: bool = False

    @model_validator(mode="after")
    def visual_limit(self) -> Self:
        """Bound the whole attempt, including images split across several messages."""
        if sum(len(message.images) for message in self.messages) > MAX_IMAGES:
            msg = "A model request supports at most four images"
            raise ValueError(msg)
        return self


class ModelResponse(BoundaryModel):
    """Provider-neutral completion and authoritative billing usage."""

    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list[ToolCall])
    usage: TokenUsage = Field(default_factory=TokenUsage)
    stop_reason: str = "stop"
    usage_known: bool = Field(default=True, exclude=True)


class ScriptedResponse(ModelResponse):
    """Optionally assert which named agent consumes a deterministic script entry."""

    agent: str | None = None


class Provider(Protocol):
    """Allow real protocol adapters and deterministic scripted replacements."""

    def complete(self, request: ModelRequest) -> ModelResponse:
        """Produce one complete assistant response."""
        ...


class ConversationCreate(BoundaryModel):
    """Bound a local conversation before accepting its first message."""

    dataset_id: str | None = None
    provider: Literal["fake", "openai", "anthropic"] = "fake"
    model: str = "fake-demo"
    dry_run: bool = False
    budget: BudgetLimits = Field(default_factory=BudgetLimits)
    max_turns: int = Field(default=12, ge=1, le=100)
    max_output_tokens: int = Field(default=1024, ge=1, le=16384)


class ConversationDefaults(BoundaryModel):
    """The provider and model a new conversation uses unless the person picks another."""

    provider: Literal["fake", "openai", "anthropic"]
    model: str
    # Set when no configured model can serve "auto": the offline demo is used and the page
    # says it is a configuration problem instead of letting the demo pass as the model.
    problem: Literal["no_model_key", "unrouted_endpoint"] | None = None
    endpoint: str | None = None


class MessageInput(BoundaryModel):
    """An idempotent user turn, independent of transport reconnects."""

    content: str = Field(min_length=1, max_length=80000)
    idempotency_key: str = Field(default_factory=new_id, min_length=1, max_length=200)
    context: PageContext | None = None
    mode: Literal["auto", "plan", "agent"] = "auto"


class ResumeInput(BoundaryModel):
    """Identify a paused plan without accepting any caller-supplied approval authority."""

    plan_id: str = Field(min_length=1, max_length=200)
    idempotency_key: str = Field(min_length=1, max_length=200)


class RejectReplanInput(BoundaryModel):
    """Request fresh planning using a rejection read exclusively from durable approval."""

    plan_id: str = Field(min_length=1, max_length=200)
    guidance: str = Field(default="", max_length=2000)


class ConversationAudit(BoundaryModel):
    """Expose durable recovery decisions independently of disposable graph checkpoints."""

    id: str
    conversation_id: str
    plan_id: str
    kind: Literal[
        "REJECTED_REPLAN_DENIED",
        "REJECTED_REPLAN",
        "RESUME_DENIED",
        "RESUME_AUTHORIZED",
        "INTERRUPT_INVALIDATED",
        "CANARY_LEAK",
        "DELEGATION_DENIED",
    ]
    reason: str
    created_at: datetime


class MemorySourceSnapshot(BoundaryModel):
    """Retain content-free resource attribution after a consumed memory is hard-deleted."""

    memory_id: str
    asset_refs: tuple[AssetRef, ...] = ()


class Conversation(BoundaryModel):
    """The durable within-session history and its configuration."""

    id: str
    actor: Literal["local"] = "local"
    config: ConversationCreate
    created_at: datetime = Field(default_factory=utcnow)
    messages: list[ChatMessage] = Field(default_factory=list[ChatMessage])
    events: list[JsonDocument] = Field(default_factory=list[JsonDocument])
    turns: int = 0
    parent_conversation_id: str | None = None
    root_conversation_id: str | None = None
    agent_name: str = "main"
    agent_path: str = "main"
    depth: int = Field(default=0, ge=0)
    parent_tool_call_id: str | None = None
    allowed_tools: list[str] | None = None
    memory_sources: tuple[MemorySourceSnapshot, ...] = ()


class ConversationLease(BoundaryModel):
    """Authorize a single writer while retaining replayable completed requests."""

    token: str
    replay: list[JsonDocument] | None = None
