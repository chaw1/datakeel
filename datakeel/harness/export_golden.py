# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Turn authorized durable conversation evidence into a sanitized Golden draft."""

import json
from pathlib import Path

import yaml

from datakeel.agent.models import AgentEvent, ConversationView
from datakeel.agent.service import get_conversation
from datakeel.core.agent_models import ChatMessage, ConversationCreate, ScriptedResponse
from datakeel.core.harness_eval import ExpectedAction, GoldenCase, GoldenExpect, GoldenTurn
from datakeel.core.models import BoundaryModel
from datakeel.harness.export_redaction import GoldenRedactor, GoldenReplacement
from datakeel.harness.export_replay import (
    ReplayChild,
    message_scripts,
    replay_children,
    replay_events,
)
from datakeel.storage.database import Database


class GoldenExportRequest(BoundaryModel):
    """Choose a local output artifact without changing the source conversation."""

    conversation_id: str
    output: Path
    case_id: str = "session-draft"
    tags: tuple[str, ...] = ()
    actor: str = "local"


def _message_turns(
    messages: list[ChatMessage],
    children: tuple[ReplayChild, ...],
) -> list[GoldenTurn]:
    turns: list[GoldenTurn] = []
    for message in messages:
        if message.role == "user":
            turns.append(GoldenTurn(input=message.content, mode="agent"))
        elif message.role == "assistant" and turns:
            turns[-1] = turns[-1].model_copy(
                update={"script": [*turns[-1].script, *message_scripts(message, children)]}
            )
    return turns or [GoldenTurn(input="[No recorded user turn]", mode="agent")]


def _intent_turns(turns: list[GoldenTurn], events: list[AgentEvent]) -> list[GoldenTurn]:
    index = 0
    for event in events:
        if event.event == "intent" and event.intent is not None and index < len(turns):
            intent = event.intent
            chain = intent.chain
            draft = intent.draft or {
                "kind": "plan" if chain else "none",
                "steps": [step.model_dump(mode="json") for step in chain.draft_steps]
                if chain
                else [],
                "question": intent.text if intent.kind == "clarify" else "",
            }
            if intent.answer is not None:
                draft = {
                    "kind": "answer",
                    "steps": [
                        {
                            "id": "s1",
                            "action": intent.answer.function,
                            "params": intent.answer.arguments,
                        }
                    ],
                }
            script = ScriptedResponse(
                agent="intent_planner", content=json.dumps(draft, ensure_ascii=False)
            )
            turns[index] = turns[index].model_copy(
                update={
                    "mode": "plan",
                    "context": chain.context if chain else None,
                    "script": [script],
                }
            )
        if event.event == "done" and event.agent_path == "main":
            index += 1
    return turns


def _expectations(conversation: ConversationView) -> GoldenExpect:
    events = conversation.events
    executions: dict[str, set[str]] = {}
    for event in events:
        run = event.outcome.run if event.outcome else None
        if run is not None and run.status == "SUCCEEDED":
            executions.setdefault(run.action_type, set()).add(run.id)
    actions = [
        ExpectedAction(
            action_type=event.outcome.plan.action_type,
            requires_approval=event.outcome.plan.requires_approval,
            executions=len(executions.get(event.outcome.plan.action_type, set())),
        )
        for event in events
        if event.event == "plan" and event.outcome and event.outcome.plan
    ]
    sequence = [event.call.name for event in events if event.event == "tool_call" and event.call]
    if not events:
        sequence = [call.name for message in conversation.messages for call in message.tool_calls]
    intents = [event.intent for event in events if event.intent is not None]
    return GoldenExpect(
        tool_sequence=sequence,
        actions=actions,
        intent_kinds=[intent.kind for intent in intents] if intents else None,
        chain_actions=[
            [step.action for step in intent.chain.steps]
            for intent in intents
            if intent.chain is not None
        ]
        if intents
        else None,
        answer_contains=[answer]
        if (
            answer := next(
                (
                    message.content
                    for message in reversed(conversation.messages)
                    if message.role == "assistant" and message.content
                ),
                "",
            )
        )
        else [],
        max_turns=max(20, conversation.turns * 2),
        max_tokens=max(100_000, sum(event.tokens for event in events) * 2),
    )


def golden_draft(
    conversation: ConversationView,
    request: GoldenExportRequest,
    children: tuple[ReplayChild, ...] = (),
) -> GoldenCase:
    """Keep observed calls and policy assertions while removing private source values."""
    replacements: list[GoldenReplacement] = []
    if conversation.config.dataset_id:
        replacements.append(
            GoldenReplacement(original=conversation.config.dataset_id, replacement="{{dataset_id}}")
        )
    redactor = GoldenRedactor(replacements)
    redactor.collect(conversation.model_dump(mode="json"))
    for child in children:
        redactor.collect(child.conversation.model_dump(mode="json"))
    conversation = conversation.model_copy(
        update={"events": replay_events(conversation.events, children)}
    )
    draft = GoldenCase(
        id=request.case_id,
        description="Draft from a persisted conversation; review before promotion.",
        tags=request.tags,
        draft_notes=(
            "Sanitized draft: replace resource placeholders with generated fixture bindings.",
            "Review human approval/resume decisions and specialist scripts before promotion.",
            "Planner scripts reconstruct checked intent evidence; review original model behavior.",
            "Replay executes real tools only inside an isolated generated Golden fixture.",
        ),
        config=ConversationCreate(
            provider="fake",
            model="fake-script",
            dataset_id="{{dataset_id}}" if conversation.config.dataset_id else None,
            dry_run=conversation.config.dry_run,
            budget=conversation.config.budget,
            max_turns=conversation.config.max_turns,
            max_output_tokens=conversation.config.max_output_tokens,
        ),
        turns=_intent_turns(_message_turns(conversation.messages, children), conversation.events),
        expect=_expectations(conversation),
    )
    payload = draft.model_dump(mode="json")
    redactor.collect(payload)
    return GoldenCase.model_validate(redactor.value(payload))


def export_golden(db: Database, request: GoldenExportRequest) -> GoldenCase:
    """Authorize the source, sanitize every field, then write a loadable YAML draft."""
    conversation = get_conversation(db, request.conversation_id, actor=request.actor)
    children = replay_children(db, request.conversation_id, request.actor)
    draft = golden_draft(conversation, request, children)
    # safe_dump has no Python tags; the normal Golden loader validates this exact schema.
    encoded = yaml.safe_dump(draft.model_dump(mode="json"), allow_unicode=True, sort_keys=False)
    request.output.write_text(encoded, encoding="utf-8")
    return draft
