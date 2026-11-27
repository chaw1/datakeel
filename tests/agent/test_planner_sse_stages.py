# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Planner progress is live transport state, never persisted or replayed evidence."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from datakeel.agent.models import TRANSIENT_EVENTS, AgentEvent
from datakeel.agent.providers import FakeProvider
from datakeel.agent.service import create_conversation, get_conversation, send_message
from datakeel.api.app import create_app
from datakeel.core.agent_models import ConversationCreate, MessageInput, ScriptedResponse
from datakeel.intents.model_parse import AGENT_NAME
from tests.asgi_client import TestClient

if TYPE_CHECKING:
    from datakeel.storage.database import Database

STAGES = ["context", "parse", "resolve", "validate", "plan", "ready"]


def _provider() -> FakeProvider:
    return FakeProvider(
        [
            ScriptedResponse(
                agent=AGENT_NAME,
                content=json.dumps(
                    {
                        "kind": "plan",
                        "steps": [
                            {
                                "id": "s1",
                                "action": "create_label_set",
                                "params": {
                                    "name": "Vehicles",
                                    "labels": [{"id": "car", "name": "car"}],
                                },
                            }
                        ],
                    }
                ),
            )
        ]
    )


def test_planner_yields_before_model_and_persists_only_authoritative_events(db: Database) -> None:
    """The consumer observes context/parse while the model has not executed yet."""
    conversation = create_conversation(db, ConversationCreate())
    provider = _provider()
    request = MessageInput(content="Create a vehicle label set with car", idempotency_key="stages")
    stream = send_message(db, conversation.id, request, provider=provider)
    first = next(stream)
    assert first.stage == "context"
    second = next(stream)
    assert second.stage == "parse"
    assert provider.requests == []
    rest = list(stream)
    assert [
        event.stage for event in [first, second, *rest] if event.event == "planner_stage"
    ] == STAGES
    assert rest[-2].event == "intent"
    assert rest[-1].event == "done"
    saved = get_conversation(db, conversation.id)
    assert all(event.event not in TRANSIENT_EVENTS for event in saved.events)
    replay = list(send_message(db, conversation.id, request, provider=provider))
    assert replay == [event for event in rest if event.event not in TRANSIENT_EVENTS]
    assert len(provider.requests) == 1


def test_http_sse_stages_do_not_enter_exports_or_idempotent_replays(db: Database) -> None:
    """The real HTTP transport, both export formats and replay share transient filtering."""
    with TestClient(create_app(db)) as client:
        created = client.post("/api/agent/conversations", json={}).json()
        url = f"/api/agent/conversations/{created['id']}"
        # The offline demo's recipe requires no provider or network credentials.
        body = {"content": "create a label set", "mode": "plan", "idempotency_key": "http-stages"}
        response = client.post(f"{url}/messages", json=body)
        events = [
            AgentEvent.model_validate_json(line[6:])
            for line in response.text.splitlines()
            if line.startswith("data: ")
        ]
        stages = [event.stage for event in events if event.event == "planner_stage"]
        assert stages[0] == "context"
        assert stages[-1] == "ready"
        assert response.text.index('"planner_stage"') < response.text.index('"done"')
        assert all(event["event"] != "planner_stage" for event in client.get(url).json()["events"])
        for export_format in ("json", "markdown"):
            exported = client.get(f"{url}/export?format={export_format}")
            assert exported.status_code == 200
            assert "planner_stage" not in exported.text
        assert "planner_stage" not in client.post(f"{url}/messages", json=body).text
