# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Keep redacted export bytes stable across route-module refactoring."""

from __future__ import annotations

from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from datakeel.agent.models import AgentEvent
from datakeel.api.app import create_app
from datakeel.api.routes.agent import ConversationReport
from datakeel.core.agent_models import ChatMessage, Conversation, ConversationCreate, ToolCall
from datakeel.core.models import JsonDocument
from datakeel.storage.conversation_store import store
from tests.asgi_client import TestClient

if TYPE_CHECKING:
    from datakeel.storage.database import Database


@pytest.mark.parametrize("export_format", ["markdown", "json"])
def test_export_when_module_split_preserves_redacted_download(
    db: Database, monkeypatch: pytest.MonkeyPatch, export_format: str
) -> None:
    """Compare full headers and payload against downloads captured before the split."""
    at = datetime(2026, 1, 1, tzinfo=UTC)
    monkeypatch.setattr(import_module(ConversationReport.__module__), "utcnow", lambda: at)
    call = ToolCall(
        id="export-call",
        name="inspect_metadata",
        arguments=JsonDocument(
            {
                "api_key": "opaque-fixture",
                "note": "<generated>|sample\\line\nnext",
            }
        ),
    )
    event = AgentEvent(id="export-event", event="tool_call", call=call)
    root = store(
        db,
        Conversation(
            id='contract"session',
            created_at=at,
            config=ConversationCreate(),
            messages=[ChatMessage(role="user", content="Inspect dkc_" + "abc123" * 4)],
            events=[JsonDocument(event.model_dump(mode="json"))],
        ),
    )
    with TestClient(create_app(db)) as client:
        response = client.get(f"/api/agent/conversations/{root.id}/export?format={export_format}")
        if export_format == "markdown":
            default = client.get(f"/api/agent/conversations/{root.id}/export")
            assert default.content == response.content
            assert default.headers == response.headers
    suffix = "md" if export_format == "markdown" else "json"
    assert response.status_code == 200
    assert response.headers["content-type"] == (
        "text/markdown; charset=utf-8" if suffix == "md" else "application/json"
    )
    assert response.headers["content-disposition"] == (
        f'attachment; filename="datakeel-conversation-contract_session.{suffix}"'
    )
    expected = Path(__file__).with_name("fixtures") / f"agent-export.{suffix}"
    assert response.content == expected.read_bytes()
