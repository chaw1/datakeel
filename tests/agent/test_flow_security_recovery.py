# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""A fresh interpreter can read the durable session but has no live task authority."""

from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from sqlalchemy import text
from sqlalchemy.engine import URL

from datakeel.agent.dispatch import ToolDispatcher, create_strict_conversation
from datakeel.agent.guards import LoopGuard
from datakeel.core.agent_models import ConversationCreate, MessageInput, ToolCall
from datakeel.core.flow_policy_models import ExactSet, PolicySnapshot, TaskCapability
from datakeel.core.models import JsonDocument
from datakeel.datasets.views import DatasetView
from datakeel.storage.conversation_store import begin
from datakeel.storage.database import Database
from datakeel.storage.tool_invocations import list_invocations
from tests.db_templates import schema_database


def _reopen(url: URL, schema: str, session: str, token: str, call_json: str) -> str | None:
    db = (
        schema_database(url, schema)
        if schema
        else Database(url.render_as_string(hide_password=False))
    )
    try:
        dispatcher = ToolDispatcher(db, session, token, LoopGuard())
        _, reason = dispatcher.dispatch(ToolCall.model_validate_json(call_json), dry_run=False)
        return reason
    finally:
        db.engine.dispose()


def test_fresh_process_denies_previously_allowed_invocation(
    db: Database, dataset: DatasetView
) -> None:
    """A fresh worker reopens this fixture's database and attempts the same recorded call."""
    profile = PolicySnapshot(
        actor="local",
        task_id="generated-restart",
        dataset_id=dataset.id,
        capabilities=(
            TaskCapability(
                tool="search_files",
                origins=frozenset({"derived"}),
                arguments=(ExactSet(path=("dataset_id",), values=(dataset.id,)),),
            ),
        ),
    )
    task = create_strict_conversation(
        db, ConversationCreate(dataset_id=dataset.id), profile, actor="local"
    )
    lease = begin(db, task.id, MessageInput(content="Review"))
    call = ToolCall(name="search_files", arguments=JsonDocument({"dataset_id": dataset.id}))
    dispatcher = ToolDispatcher(db, task.id, lease.token, LoopGuard())
    events, reason = dispatcher.dispatch(call, dry_run=False)
    assert reason is None
    assert events[0].outcome is not None
    assert events[0].outcome.status == "SUCCEEDED"
    rows = list_invocations(db, task.id)
    assert len(rows) == 1
    with db.engine.connect() as connection:
        schema = "" if db.sqlite else connection.scalar(text("SELECT current_schema()"))
    assert isinstance(schema, str)
    with ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn")) as worker:
        blocked = worker.submit(
            _reopen, db.engine.url, schema, task.id, lease.token, call.model_dump_json()
        ).result(timeout=45)
    assert blocked == "flow_policy_unavailable"
    assert list_invocations(db, task.id) == rows
