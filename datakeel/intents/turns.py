# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Let the Agent dialog hand a sentence to the planner before the free conversation.

Real providers get rules first, then metered planner rounds with model fallbacks. The offline
demo provider only uses the deterministic recipes. A scripted test provider opts in only
when its next scripted response is addressed to the ``intent_planner`` agent, so existing
scripts keep their exact behaviour.
"""

from collections.abc import Generator
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from datakeel.agent.demo import DemoProvider
from datakeel.agent.models import AgentEvent
from datakeel.agent.providers import FakeProvider
from datakeel.core.agent_models import ChatMessage, Conversation, Provider, ScriptedResponse
from datakeel.core.errors import DatakeelError
from datakeel.core.intent_models import IntentResult, PageContext
from datakeel.intents.drafts import language_of
from datakeel.intents.model_calls import PlannerCalls
from datakeel.intents.model_parse import AGENT_NAME
from datakeel.intents.outcomes import internal_error, unsupported
from datakeel.intents.planner import ModelAccess, PlannerTurn, conversation_focus, plan_turn_stages
from datakeel.intents.progress import PlannerStage
from datakeel.storage import conversation_store as memory
from datakeel.storage.database import Database
from datakeel.storage.identity_sessions import session_actor

PlannerMode = Literal["off", "rules", "model"]


class PlannerExploreSettings(BaseSettings):
    """Resolve planner exploration thresholds from DATAKEEL_ env without touching frozen core."""

    model_config = SettingsConfigDict(env_prefix="DATAKEEL_", extra="ignore", frozen=True)
    intent_planner_explore: Literal["off", "auto", "on"] = "auto"
    intent_planner_explore_threshold: int = Field(default=60, ge=1, le=5000)


def planner_mode(
    provider: Provider, context: PageContext | None, mode: Literal["auto", "plan", "agent"] = "auto"
) -> PlannerMode:
    """Decide how much of the planner this provider may use.

    Automatic mode retains context-based selection and scripted-provider opt-in. Explicit
    agent mode bypasses planning; plan mode also enables planning without page context.
    """
    if mode == "agent":
        return "off"
    if isinstance(provider, FakeProvider):
        head = provider.script[0] if provider.script else None
        engaged = isinstance(head, ScriptedResponse) and head.agent == AGENT_NAME
        return "model" if engaged else "off"
    if context is None and mode == "auto":
        return "off"
    return "rules" if isinstance(provider, DemoProvider) else "model"


def _with_workspace(context: PageContext, conversation: Conversation) -> PageContext:
    """A conversation opened on a dataset keeps that dataset as the default page."""
    if context.dataset_id is None and conversation.config.dataset_id is not None:
        return context.model_copy(update={"dataset_id": conversation.config.dataset_id})
    return context


def pending_question(conversation: Conversation) -> IntentResult | None:
    """The previous turn's open question, if that turn ended with one."""
    for document in reversed(conversation.events):
        kind = document.root.get("event")
        if kind in {"done", "route"}:
            continue
        if kind != "intent":
            return None
        event = AgentEvent.model_validate(document.root)
        return event.intent if event.intent is not None and event.intent.kind == "clarify" else None
    return None


def _access(
    db: Database, conversation: Conversation, provider: Provider, turn: PlannerTurn, token: str
) -> tuple[PlannerCalls, ModelAccess]:
    calls = PlannerCalls(db, conversation, provider, turn, token)
    settings = PlannerExploreSettings()
    explore_mode = settings.intent_planner_explore
    if isinstance(provider, FakeProvider) and explore_mode != "on":
        explore_mode = "off"
    return calls, ModelAccess(
        model=calls.route.model,
        allowed=True,
        explore_mode=explore_mode,
        explore_threshold=settings.intent_planner_explore_threshold,
    )


def planner_events(
    db: Database,
    conversation: Conversation,
    provider: Provider,
    context: PageContext | None,
    token: str,
    mode: Literal["auto", "plan", "agent"] = "auto",
) -> Generator[AgentEvent, None, bool]:
    """Stream planning; False leaves the turn to the free conversation."""
    selected = planner_mode(provider, context, mode)
    if selected == "off":
        return False
    text = next(item.content for item in reversed(conversation.messages) if item.role == "user")
    turn = PlannerTurn(
        text=text,
        actor=session_actor(db, conversation.id),
        conversation_id=conversation.id,
        context=_with_workspace(context or PageContext(), conversation),
        pending=pending_question(conversation),
        focus=conversation_focus(db, conversation.id),
    )
    rules_only = (None, ModelAccess(read_rules=False))
    calls, access = (
        _access(db, conversation, provider, turn, token) if selected == "model" else rules_only
    )
    head = provider.script[0] if isinstance(provider, FakeProvider) and provider.script else None
    try:
        result = yield from _stage_events(
            plan_turn_stages(db, turn, complete=calls.complete if calls else None, access=access)
        )
    except DatakeelError:
        result = internal_error(text, language_of(text)) if selected == "model" else None
    if result is None and selected == "model":
        # A real model was in the loop: answer every sentence instead of a silent free loop.
        result = unsupported(text, language_of(text))
    if (
        isinstance(provider, FakeProvider)
        and head is not None
        and provider.script
        and provider.script[0] is head
    ):
        # The rules answered without the model; drop the scripted planner response unused.
        provider.script.pop(0)
    if result is None:
        return False
    memory.append(
        db,
        conversation.id,
        token,
        message=ChatMessage(role="assistant", content=result.text),
        model_call=bool(calls and calls.account.attempts),
    )
    yield AgentEvent(
        event="intent",
        intent=result,
        text=result.text,
        agent_name=AGENT_NAME,
        used_memory_ids=calls.used_memory_ids if calls else [],
    )
    return True


def _stage_events(
    stages: Generator[PlannerStage, None, IntentResult | None],
) -> Generator[AgentEvent, None, IntentResult | None]:
    while True:
        try:
            stage = next(stages)
        except StopIteration as finished:
            return finished.value
        yield AgentEvent(event="planner_stage", stage=stage, agent_name=AGENT_NAME)
