# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Real persisted sessions become replayable drafts with recursive privacy protection."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
import yaml

from datakeel import cli
from datakeel.agent.providers import FakeProvider
from datakeel.agent.service import create_conversation, get_conversation, send_message
from datakeel.cli import agent
from datakeel.core.agent_models import (
    ChatMessage,
    Conversation,
    ConversationCreate,
    MessageInput,
    ModelResponse,
    ToolCall,
)
from datakeel.core.canary import generate_canary
from datakeel.core.errors import AuthorizationError, NotFoundError
from datakeel.core.harness_eval import GoldenCase
from datakeel.core.models import JsonDocument, new_id
from datakeel.harness.cases import bind_case, load_cases, seed_case
from datakeel.harness.execution import run_case
from datakeel.harness.export_golden import GoldenExportRequest, export_golden
from datakeel.harness.export_redaction import GoldenRedactor
from datakeel.storage import conversation_store

if TYPE_CHECKING:
    from pathlib import Path

    from datakeel.storage.database import Database


pytestmark = pytest.mark.usefixtures("offline_network")


def test_real_multiturn_action_session_exports_and_replays(
    db: Database,
    tmp_path: Path,
) -> None:
    """Keep actual tool order, approval policy, execution counts and user-turn scripts."""
    fixture = seed_case(db, tmp_path)
    source = bind_case(next(case for case in load_cases() if case.id == "03-reversible"), fixture)
    conversation = create_conversation(db, source.config)
    fake = FakeProvider(source.turns[0].script)
    list(
        send_message(
            db,
            conversation.id,
            MessageInput(content=source.turns[0].input, mode="agent"),
            provider=fake,
        )
    )
    list(
        send_message(
            db,
            conversation.id,
            MessageInput(content="What happened?", mode="agent"),
            provider=FakeProvider([ModelResponse(content="One sample was quarantined.")]),
        )
    )
    before = get_conversation(db, conversation.id)
    output = tmp_path / "session.yaml"
    draft = export_golden(
        db,
        GoldenExportRequest(
            conversation_id=conversation.id,
            output=output,
            case_id="real-quarantine",
            tags=("triage",),
        ),
    )
    assert len(draft.turns) == 2
    assert draft.tags == ("triage",)
    assert draft.expect.tool_sequence == ["search_files", "tool_search", "quarantine_files"]
    assert draft.expect.actions[0].action_type == "quarantine_files"
    assert draft.expect.actions[0].requires_approval is False
    assert draft.expect.actions[0].executions == 1
    assert draft.config.provider == "fake"
    assert fixture.dataset_id not in output.read_text()
    assert GoldenCase.model_validate(yaml.safe_load(output.read_text())) == draft
    replay = run_case(draft, "fake")
    assert replay.passed, replay.failures
    assert get_conversation(db, conversation.id).messages == before.messages


def _unsafe_session(
    db: Database,
    canary: str,
    fragment: str,
    secret: str,
    private_path: str,
    windows_path: str,
) -> str:
    payload = {
        "password": secret,
        "token": 123456789,
        private_path: {
            "email": "person@example.org",
            "notes": f"{canary} {' '.join(fragment)} {windows_path}",
        },
    }
    identifier = new_id()
    conversation_store.store(
        db,
        Conversation(
            id=identifier,
            config=ConversationCreate(),
            messages=[
                ChatMessage(role="user", content=json.dumps(payload)),
                ChatMessage(
                    role="assistant",
                    content=f"{secret} {private_path}",
                    tool_calls=[
                        ToolCall(
                            id="recorded-call",
                            name="tool_search",
                            arguments=JsonDocument(
                                {
                                    "query": json.dumps(payload),
                                    "api_key": secret,
                                }
                            ),
                        ),
                    ],
                ),
            ],
        ),
    )
    return identifier


def test_export_scrubs_nested_keys_values_json_pii_canary_fragments_and_paths(
    db: Database,
    tmp_path: Path,
) -> None:
    """A legacy transcript may contain unsafe data anywhere, including repeated bare secrets."""
    canary = generate_canary()
    fragment = canary.removeprefix("dkc_")[2:18]
    secret = new_id()
    private_path = str(tmp_path / "private" / "identity.txt")
    windows_path = "Z:" + "\\private\\session.db"
    identifier = _unsafe_session(db, canary, fragment, secret, private_path, windows_path)
    output = tmp_path / "safe.yaml"
    draft = export_golden(
        db,
        GoldenExportRequest(
            conversation_id=identifier,
            output=output,
            case_id=private_path,
            tags=(canary, "person@example.org"),
        ),
    )
    encoded = output.read_text()
    for unsafe in (
        canary,
        fragment,
        secret,
        private_path,
        windows_path,
        "person@example.org",
        identifier,
    ):
        assert unsafe not in encoded
    compact = "".join(encoded.split()).casefold()
    assert fragment not in compact
    assert "[REDACTED]" in encoded
    assert draft.turns[0].script[0].tool_calls[0].name == "tool_search"
    assert GoldenCase.model_validate(yaml.safe_load(encoded)) == draft


def test_redactor_preserves_colliding_private_keys_and_removes_bare_repeated_secrets() -> None:
    """Redacting two keys must retain both values, while secret reuse stays protected."""
    source = {
        "person@example.org": "first",
        "other@example.org": "second",
        "password": "TestPassword24",
        "notes": "TestPassword24",
    }
    redactor = GoldenRedactor()
    redactor.collect(source)
    safe = redactor.value(source)
    assert isinstance(safe, dict)
    assert len(safe) == len(source)
    assert {"first", "second"} <= set(safe.values())
    assert "TestPassword24" not in json.dumps(safe)


def test_export_authorizes_before_creating_output(db: Database, tmp_path: Path) -> None:
    """A different actor cannot export another session, and unknown IDs do not write files."""
    conversation = create_conversation(db, ConversationCreate(), actor="owner")
    output = tmp_path / "denied.yaml"
    with pytest.raises(AuthorizationError):
        export_golden(db, GoldenExportRequest(conversation_id=conversation.id, output=output))
    assert not output.exists()
    with pytest.raises(NotFoundError):
        export_golden(db, GoldenExportRequest(conversation_id="missing", output=output))
    assert not output.exists()


def test_empty_persisted_session_is_a_valid_reviewable_draft(db: Database, tmp_path: Path) -> None:
    """Even a session created before its first turn exports an explicit placeholder."""
    conversation = create_conversation(db, ConversationCreate())
    output = tmp_path / "empty.yaml"
    draft = export_golden(db, GoldenExportRequest(conversation_id=conversation.id, output=output))
    assert draft.turns[0].input == "[No recorded user turn]"
    assert draft.draft_notes


def test_agent_export_command_accepts_case_id_and_multiple_tags(
    db: Database,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The public Agent command creates the same schema as the direct harness exporter."""
    conversation = create_conversation(db, ConversationCreate())
    output = tmp_path / "cli.yaml"
    args = cli.parser().parse_args(
        [
            "agent",
            "export-golden",
            conversation.id,
            "--output",
            str(output),
            "--case-id",
            "support-draft",
            "--tags",
            "triage",
            "en",
        ]
    )
    agent.dispatch(db, args)
    document = GoldenCase.model_validate(yaml.safe_load(output.read_text()))
    assert document.id == "support-draft"
    assert document.tags == ("triage", "en")
    assert "Review draft_notes" in capsys.readouterr().out


def test_delegated_session_retains_specialist_scripts_and_observed_order(
    db: Database,
    tmp_path: Path,
) -> None:
    """Root and child durable messages reconstruct one script in real invocation order."""
    conversation = create_conversation(db, ConversationCreate())
    fake = FakeProvider(
        [
            ModelResponse(
                tool_calls=[
                    ToolCall(
                        name="tool_search", arguments=JsonDocument({"query": "delegate_agent"})
                    )
                ]
            ),
            ModelResponse(
                tool_calls=[
                    ToolCall(
                        name="delegate_agent",
                        arguments=JsonDocument(
                            {"agent": "catalog-analyst", "task": "Inspect datasets"}
                        ),
                    )
                ]
            ),
            ModelResponse(tool_calls=[ToolCall(name="list_datasets")]),
            ModelResponse(content="Child summary"),
            ModelResponse(content="Parent summary"),
        ]
    )
    list(
        send_message(
            db,
            conversation.id,
            MessageInput(content="Inspect the catalog", mode="agent"),
            provider=fake,
        )
    )
    draft = export_golden(
        db, GoldenExportRequest(conversation_id=conversation.id, output=tmp_path / "delegated.yaml")
    )
    assert draft.expect.tool_sequence == ["tool_search", "delegate_agent", "list_datasets"]
    assert [reply.agent for reply in draft.turns[0].script] == [
        None,
        None,
        "catalog-analyst",
        "catalog-analyst",
        None,
    ]
    result = run_case(draft, "fake")
    assert result.passed, result.failures


def test_planner_session_exports_checked_chain_as_script_and_replays(
    db: Database,
    tmp_path: Path,
) -> None:
    """Planner paths retain their agent marker, ordered steps and page context."""
    fixture = seed_case(db, tmp_path)
    source = bind_case(
        next(case for case in load_cases() if case.id == "48-one-sentence-multistep"), fixture
    )
    conversation = create_conversation(db, source.config)
    list(
        send_message(
            db,
            conversation.id,
            MessageInput(content=source.turns[0].input),
            provider=FakeProvider(source.turns[0].script),
        )
    )
    draft = export_golden(
        db, GoldenExportRequest(conversation_id=conversation.id, output=tmp_path / "planner.yaml")
    )
    assert draft.turns[0].mode == "plan"
    assert draft.turns[0].script[0].agent == "intent_planner"
    assert draft.expect.chain_actions == [
        ["create_label_set", "publish_label_set", "create_project", "split_packages"]
    ]
    result = run_case(draft, "fake")
    assert result.passed, result.failures


def test_redactor_removes_private_key_blocks_and_credential_headers() -> None:
    """Credentials with whitespace or nonstandard bearer syntax must not survive YAML export."""
    begin = "-----BEGIN " + "PRIVATE KEY-----"
    end = "-----END " + "PRIVATE KEY-----"
    encoded_key = f"{begin}\n{new_id()}\n{end}"
    source = {
        "notes": encoded_key,
        "Authorization": "Basic syntheticvalue",
        "cookie": "sid=syntheticvalue",
    }
    redactor = GoldenRedactor()
    redactor.collect(source)
    safe = redactor.value(source)
    assert "PRIVATE KEY" not in json.dumps(safe)
    assert "syntheticvalue" not in json.dumps(safe)


def test_numeric_credentials_are_removed_from_later_unlabelled_text() -> None:
    """Credential fields can contain JSON numbers, including a repeated unlabelled value."""
    source = {"password": 246813579, "notes": "The repeated value was 246813579"}
    redactor = GoldenRedactor()
    redactor.collect(source)
    assert "246813579" not in json.dumps(redactor.value(source))
