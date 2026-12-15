# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Offline, explicitly scoped rehearsal of a review using real stored tool facts."""

import re

from pydantic import ValidationError

from datakeel.core.agent_models import ChatMessage, ModelRequest, ModelResponse, ToolCall
from datakeel.core.annotation_precedents import AnnotationPrecedents
from datakeel.core.models import JsonDocument
from datakeel.core.production_precedents import ProductionPrecedents
from datakeel.ontology.precedent_text import annotation_text, production_text
from datakeel.ontology.tool_models import ToolOutcome

_CUES = (
    "人工纠错",
    "返工先例",
    "质检先例",
    "标注先例",
    "历史纠错",
    "历史返工",
    "纠错经验",
    "质检经验",
    "annotation precedents",
    "human correction",
    "review precedents",
    "prior repairs",
    "annotation_precedents",
    "production_precedents",
)
_PRODUCTION = ("production", "prelabel", "生产任务", "预标注", "模型草稿")
_IDS = re.compile(r"(?<!\w)(project_id|task_id)=([a-zA-Z0-9_-]+)(?=$|[\s,\uff0c。?])")


def _render(
    message: ChatMessage, name: str, scope: dict[str, str], *, zh: bool
) -> ModelResponse | None:
    """Folded, failed and out-of-scope receipts cannot establish a past decision."""
    try:
        outcome = ToolOutcome.model_validate_json(message.content)
        if outcome.name != name or outcome.status != "SUCCEEDED":
            return None
        payload = outcome.content.root.get("data")
        if not isinstance(payload, dict) or any(
            payload.get(key) != value for key, value in scope.items()
        ):
            return None
        answer = (
            annotation_text(AnnotationPrecedents.model_validate(payload), zh=zh)
            if name == "annotation_precedents"
            else production_text(ProductionPrecedents.model_validate(payload), zh=zh)
        )
    except ValidationError:
        return None
    return ModelResponse(content=answer)


def _query(
    request: ModelRequest, tools: list[ChatMessage], name: str, scope: dict[str, str], *, zh: bool
) -> ModelResponse:
    for message in reversed(tools):
        if message.name == name:
            if answer := _render(message, name, scope, zh=zh):
                return answer
            break
    else:
        loaded = any(tool.name == name for tool in request.tools)
        if loaded or not any(item.name == "tool_search" for item in tools):
            return ModelResponse(
                tool_calls=[
                    ToolCall(
                        name=name if loaded else "tool_search",
                        arguments=JsonDocument.model_validate(scope if loaded else {"query": name}),
                    )
                ],
                stop_reason="tool_calls",
            )
    return ModelResponse(
        content="未能核实当前先例。" if zh else "Could not verify current examples."
    )


def respond_precedents(
    request: ModelRequest, text: str, facts: JsonDocument, tools: list[ChatMessage]
) -> ModelResponse | None:
    """Select a dataset from the session or require both explicit task coordinates."""
    if not any(cue in text for cue in _CUES):
        return None
    zh = any("\u4e00" <= char <= "\u9fff" for char in text)
    if any(cue in text for cue in _PRODUCTION):
        raw = next(
            (m.content for m in reversed(request.messages) if m.role == "user" and not m.name), text
        )
        pairs = _IDS.findall(raw)
        scope = dict(pairs)
        if len(pairs) == len(scope) and set(scope) == {"project_id", "task_id"}:
            return _query(request, tools, "production_precedents", scope, zh=zh)
        return ModelResponse(
            content=(
                "请在问题里提供 project_id=项目ID 和 task_id=任务ID 以查询 production_precedents。"
                if zh
                else "Provide project_id=ID and task_id=ID for production_precedents."
            )
        )
    identifier = facts.root.get("dataset_id")
    if not isinstance(identifier, str):
        return ModelResponse(content="请先选择数据集。" if zh else "Select a dataset first.")
    arguments = {"dataset_id": identifier}
    version = facts.root.get("version_id")
    if isinstance(version, str):
        arguments["version_id"] = version
    return _query(request, tools, "annotation_precedents", arguments, zh=zh)
