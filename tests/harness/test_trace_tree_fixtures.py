# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Persist generated execution histories for the wire-format tests."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Literal
from unittest.mock import patch

from sqlalchemy import text

from datakeel.core.agent_models import ChatMessage, Conversation, ConversationCreate, MessageInput
from datakeel.core.harness_models import (
    BudgetRequest,
    ModelCallTrace,
    TokenSegment,
    TokenUsage,
    TraceInput,
)
from datakeel.core.models import JsonDocument, new_id
from datakeel.harness.service import reserve, settle
from datakeel.ontology.tool_models import ToolCallContext, ToolInvocationStart, ToolOutcome
from datakeel.storage import conversation_store
from datakeel.storage.conversation_rows import ConversationAuditRow
from datakeel.storage.conversation_secrets import get_canary
from datakeel.storage.tool_invocations import (
    begin_invocation,
    finish_invocation,
    invocation_identity,
)

if TYPE_CHECKING:
    import pytest

    from datakeel.storage.database import Database


def at(seconds: int) -> datetime:
    """Use an exact test clock for restart-stable overlapping activity."""
    return datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=seconds)


def ns(seconds: int) -> int:
    """Return the same known wall-clock observation in OTLP units."""
    return int(at(seconds).timestamp()) * 1_000_000_000


def configure_database(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point an independent CLI process at the existing private fixture database."""
    if not db.sqlite:
        with db.engine.begin() as connection:
            name, schema = connection.execute(
                text("SELECT current_database(), current_schema()")
            ).one()
            # The repository fixture owns and drops this UUID database. Let fresh CLI
            # connections use the same schema as the fixture's per-engine connect hook.
            assert re.fullmatch(r"datakeel_test_[a-f0-9]{32}", name)
            assert re.fullmatch(r"test_[a-f0-9]{32}", schema)
            connection.exec_driver_sql(f'ALTER DATABASE "{name}" SET search_path TO "{schema}"')
    monkeypatch.setenv("DATAKEEL_DATABASE_URL", db.engine.url.render_as_string(hide_password=False))


def _session(db: Database, parent: Conversation | None, name: str, start: int) -> Conversation:
    return conversation_store.store(
        db,
        Conversation(
            id=new_id(),
            config=ConversationCreate(),
            agent_name=name,
            created_at=at(start),
            depth=int(parent is not None),
            parent_conversation_id=parent.id if parent else None,
            root_conversation_id=parent.id if parent else None,
            parent_tool_call_id=new_id() if parent else None,
            agent_path=f"main/{name}#1" if parent else "main",
            messages=[ChatMessage(role="assistant", content="private-response-content")],
            events=[JsonDocument({"caption": "private-caption-content"})],
        ),
    )


def _invocation(
    db: Database,
    session: str,
    name: str,
    call_id: str,
    start: int,
    finish: tuple[int, Literal["FAILED", "SUCCEEDED"]] | None,
) -> str:
    with patch("datakeel.storage.tool_rows.utcnow", return_value=at(start)):
        identifier = begin_invocation(
            db,
            ToolInvocationStart(
                name=name,
                context=ToolCallContext(session_id=session),
                asset_refs=[],
                arguments_digest="private-digest",
                argument_keys=["private-argument-key"],
                identifier=invocation_identity(session, call_id),
            ),
        )
    if finish:
        end, status = finish
        outcome = ToolOutcome(
            name=name,
            status=status,
            invocation_id=identifier,
            error="private-failure-detail" if status == "FAILED" else None,
            content=JsonDocument({"source": "private-tool-output"}),
        )
        with patch("datakeel.storage.tool_invocations.utcnow", return_value=at(end)):
            finish_invocation(db, outcome, (end - start) * 1000)
    return identifier


def _model(
    db: Database, accounting: str, session: Conversation | str, end: int, *, known: bool = True
) -> ModelCallTrace:
    usage = (
        TokenUsage(input_tokens=63, output_tokens=7, cache_read_tokens=11, cache_write_tokens=2)
        if known
        else TokenUsage()
    )
    reservation = reserve(
        db,
        BudgetRequest(
            conversation_id=accounting, model="fake-script", input_tokens=100, max_output_tokens=20
        ),
    )
    with patch("datakeel.storage.harness_service.utcnow", return_value=at(end)):
        return settle(
            db,
            reservation.id,
            TraceInput(
                conversation_id=session.id if isinstance(session, Conversation) else session,
                depth=session.depth if isinstance(session, Conversation) else 0,
                agent_path=session.agent_path if isinstance(session, Conversation) else "main",
                parent_tool_call_id=session.parent_tool_call_id
                if isinstance(session, Conversation)
                else None,
                accounting_conversation_id=accounting,
                turn=1,
                model="fake-script",
                provider="fake",
                segments=[TokenSegment(name="private-prompt-segment", tokens=usage.input_tokens)],
                usage=usage,
                billing_status="actual" if known else "unknown",
                latency_ms=1000,
                stop_reason="stop",
                tool_calls=0,
            ),
        )


def extraction_run(db: Database) -> str:
    """Meter two worker stages against the same run, including a partial billing observation."""
    run_id = new_id()
    for stage in ("transcription", "extraction"):
        reservation = reserve(
            db,
            BudgetRequest(
                conversation_id=run_id, model="fake-script", input_tokens=20, max_output_tokens=5
            ),
        )
        settle(
            db,
            reservation.id,
            TraceInput(
                conversation_id=run_id,
                call_type=stage,
                model="fake-script",
                provider="fake",
                turn=1,
                segments=[],
                tool_calls=0,
                latency_ms=12,
                stop_reason="stop",
                usage=TokenUsage(),
                billing_status="unknown",
                observed_usage=TokenUsage(input_tokens=7, output_tokens=1),
            ),
        )
    return run_id


@dataclass(frozen=True)
class History:
    """Expected facts recorded before any exporter starts."""

    root: str
    analyst: str
    reviewer: str
    delegates: tuple[str, str]
    failed: str
    pending: str
    models: tuple[ModelCallTrace, ...]
    audit: str
    secrets: tuple[str, ...]


def history(db: Database) -> History:
    """Create two overlapping specialists, an interrupted dispatch and an unowned model."""
    root = _session(db, None, "main", 0)
    analyst = _session(db, root, "catalog-analyst", 3)
    reviewer = _session(db, root, "evidence-reviewer", 5)
    assert analyst.parent_tool_call_id
    assert reviewer.parent_tool_call_id
    delegates = (
        _invocation(
            db, root.id, "delegate_agent", analyst.parent_tool_call_id, 2, (15, "SUCCEEDED")
        ),
        _invocation(
            db, root.id, "delegate_agent", reviewer.parent_tool_call_id, 4, (18, "SUCCEEDED")
        ),
    )
    failed = _invocation(db, analyst.id, "search_files", new_id(), 6, (13, "FAILED"))
    pending = _invocation(db, reviewer.id, "list_datasets", new_id(), 12, None)
    lease = conversation_store.begin(db, root.id, MessageInput(content="private-user-prompt"))
    models = (
        _model(db, root.id, root, 2),
        _model(db, root.id, analyst, 6),
        _model(db, root.id, reviewer, 11, known=False),
        # A UUID-shaped client-supplied session ID is indistinguishable from a lease.
        _model(db, root.id, lease.token, 10),
    )
    audit = new_id()
    with db.session() as session:
        session.add(
            ConversationAuditRow(
                id=audit,
                conversation_id=root.id,
                plan_id=new_id(),
                kind="RESUME_DENIED",
                reason="private-rejection-explanation",
                created_at=at(20).timestamp(),
            )
        )
        session.commit()
    secrets = (
        "private-",
        lease.token,
        get_canary(db, root.id),
        get_canary(db, analyst.id),
        get_canary(db, reviewer.id),
    )
    _model(db, new_id(), new_id(), 10)
    return History(
        root.id, analyst.id, reviewer.id, delegates, failed, pending, models, audit, secrets
    )


def snapshot(db: Database) -> list[object]:
    """Compare full durable rows to detect changed balances, execution or side effects."""
    statements = (
        "SELECT * FROM model_call_trace ORDER BY id",
        "SELECT * FROM budget_accounts ORDER BY key",
        "SELECT * FROM budget_reservations ORDER BY id",
        "SELECT * FROM tool_invocation ORDER BY id",
        "SELECT * FROM conversation_audit ORDER BY id",
        "SELECT * FROM conversation_requests ORDER BY conversation_id, key",
        "SELECT * FROM conversations ORDER BY id",
    )
    with db.engine.connect() as connection:
        return [connection.execute(text(statement)).all() for statement in statements]
