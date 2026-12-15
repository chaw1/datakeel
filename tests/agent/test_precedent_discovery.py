# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Discover bounded inspection and production examples only within the caller's scope."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from datakeel.agent.tools import ToolCatalog, deferred_tools, resident_tools
from datakeel.core.agent_models import Conversation, ConversationCreate, ToolCall, ToolDefinition
from datakeel.core.models import AssetRef, JsonDocument
from datakeel.mcp.catalog import tool_definitions
from datakeel.ontology.tool_models import ToolCallContext
from datakeel.ontology.tool_refs import argument_refs
from datakeel.ontology.tool_search import ToolSearchParams, search_tools

if TYPE_CHECKING:
    from datakeel.storage.database import Database


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("历史人工纠错", "annotation_precedents"),
        ("同类标注先例", "annotation_precedents"),
        ("上次返工还存在哪些缺陷", "annotation_precedents"),
        ("human correction precedents", "annotation_precedents"),
        ("annotation inspection history", "annotation_precedents"),
        ("同项目预标注人工修改先例", "production_precedents"),
        ("模型草稿怎么改", "production_precedents"),
        ("reviewed model draft edits", "production_precedents"),
        ("previously reviewed prelabel corrections", "production_precedents"),
    ],
)
def test_bilingual_precedent_queries_rank_the_correct_read_first(query: str, expected: str) -> None:
    """Rank a read ahead of approvals, updates and similar statistics in both catalogs."""
    for catalog in (deferred_tools(), tool_definitions()):
        result = search_tools(catalog, ToolSearchParams(query=query, limit=1))
        tools = result.root["tools"]
        assert isinstance(tools, list)
        assert [ToolDefinition.model_validate(tool).name for tool in tools] == [expected]


@pytest.mark.parametrize(
    ("name", "required", "optional"),
    [
        ("annotation_precedents", ["dataset_id"], {"version_id", "code", "limit"}),
        ("production_precedents", ["project_id", "task_id"], {"limit"}),
    ],
)
def test_precedent_discovery_loads_one_bounded_schema(
    db: Database, name: str, required: list[str], optional: set[str]
) -> None:
    """Discovery grants the requested read schema without adding resident tools or authority."""
    assert name not in {tool.name for tool in resident_tools()}
    catalog = ToolCatalog(Conversation(id="review", config=ConversationCreate()))
    caller = ToolCallContext(session_id=catalog.conversation.id)
    denied = catalog.invoke(db, ToolCall(name=name), caller)
    assert denied.status == "FAILED"
    assert "discover" in (denied.error or "")
    call = ToolCall(name="tool_search", arguments=JsonDocument({"query": name}))
    assert catalog.invoke(db, call, caller).status == "SUCCEEDED"
    assert set(catalog.loaded) == {name}
    exposed = next(tool for tool in tool_definitions() if tool.name == name)
    assert exposed.description == catalog.loaded[name].description
    for definition in (catalog.loaded[name], exposed):
        schema = definition.parameters.root
        assert schema["required"] == required
        assert schema["additionalProperties"] is False
        properties = schema["properties"]
        assert isinstance(properties, dict)
        assert set(properties) == set(required) | optional
        limit = properties["limit"]
        assert isinstance(limit, dict)
        assert (limit["minimum"], limit["maximum"]) == (1, 5)


def test_production_precedent_references_use_the_annotation_task_namespace() -> None:
    """The production task must never resolve as a processing job with a similar ID."""
    refs = argument_refs("production_precedents", {"project_id": "project", "task_id": "task"})
    assert AssetRef(asset_type="production_task", asset_id="task") in refs
    assert AssetRef(asset_type="task", asset_id="task") not in refs
