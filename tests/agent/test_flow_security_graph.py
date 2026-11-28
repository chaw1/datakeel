# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise strict policy through the real graph and its independent specialist scheduler."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from datakeel.agent.dispatch import ToolDispatcher, create_strict_conversation
from datakeel.agent.guards import LoopGuard
from datakeel.agent.providers import FakeProvider
from datakeel.agent.service import send_message
from datakeel.core.agent_models import ConversationCreate, MessageInput, ModelResponse, ToolCall
from datakeel.core.flow_policy_models import ExactSet, IntRange, PolicySnapshot, TaskCapability
from datakeel.core.models import AssetRef, JsonDocument
from datakeel.storage.conversation_store import begin, list_all
from datakeel.storage.tool_invocations import list_invocations
from tests.assets.entry_helpers import grant, publish, revoke
from tests.delegation.test_execution import request, search

if TYPE_CHECKING:
    import pytest

    from datakeel.datasets.views import DatasetView
    from datakeel.storage.database import Database


class _ParallelProvider(FakeProvider):
    parallel_safe = True


def _grant(tool: str, **parameters: str) -> TaskCapability:
    return TaskCapability(
        tool=tool,
        origins=frozenset({"derived"}),
        arguments=tuple(
            ExactSet(path=(field,), values=(value,)) for field, value in parameters.items()
        ),
    )


def test_denied_delegation_prefix_creates_no_children(db: Database, dataset: DatasetView) -> None:
    """Both specialists qualify for the graph's parallel planner but neither has a task grant."""
    profile = PolicySnapshot(
        task_id="generated-queue",
        actor="local",
        dataset_id=dataset.id,
        capabilities=(_grant("tool_search", query="delegate_agent"),),
    )
    task = create_strict_conversation(
        db, ConversationCreate(dataset_id=dataset.id), profile, actor="local"
    )
    batch = ModelResponse(
        tool_calls=[
            request(name=name).tool_calls[0] for name in ("production-ops", "training-auditor")
        ]
    )
    provider = _ParallelProvider([search(), batch])
    events = list(
        send_message(
            db, task.id, MessageInput(content="Inspect samples", mode="agent"), provider=provider
        )
    )

    assert [item.id for item in list_all(db, include_children=True)] == [task.id]
    assert [item.name for item in list_invocations(db)] == ["tool_search"]
    assert any(event.stop_reason == "flow_tool" for event in events)
    assert len(provider.requests) == 2


def _delegation_profile(dataset_id: str, *extra: TaskCapability) -> PolicySnapshot:
    return PolicySnapshot(
        task_id="generated-delegate",
        actor="local",
        dataset_id=dataset_id,
        capabilities=(
            _grant("tool_search", query="delegate_agent"),
            _grant("delegate_agent", agent="catalog-analyst", task="child task"),
            *extra,
        ),
    )


def _assert_child_read_confined(db: Database, root_id: str, dataset_id: str, tool: str) -> None:
    read = ToolCall(name=tool, arguments=JsonDocument({"dataset_id": dataset_id}))
    provider = FakeProvider(
        [search(), request(), ModelResponse(tool_calls=[read]), ModelResponse(content="Finished.")]
    )
    events = list(
        send_message(
            db, root_id, MessageInput(content="Inspect samples", mode="agent"), provider=provider
        )
    )

    children = [
        row for row in list_all(db, include_children=True) if row.parent_conversation_id == root_id
    ]
    assert len(children) == 1
    assert not any(item.session_id == children[0].id for item in list_invocations(db)), (
        "Child entered the tool catalog outside the parent and specialist intersection"
    )
    assert any(
        event.stop_reason == "flow_tool" and event.agent_name == "catalog-analyst"
        for event in events
    )


def test_child_cannot_gain_parent_denied_read(
    db: Database, dataset: DatasetView, caplog: pytest.LogCaptureFixture
) -> None:
    """A specialist with a native read tool cannot acquire it via a wider proposal."""
    profile = _delegation_profile(dataset.id)
    caplog.set_level(logging.INFO, logger="datakeel.flow_security")
    task = create_strict_conversation(
        db, ConversationCreate(dataset_id=dataset.id), profile, actor="local"
    )
    task.narrow(_delegation_profile(dataset.id, _grant("search_files", dataset_id=dataset.id)))
    messages = [r.getMessage() for r in caplog.records if r.name == "datakeel.flow_security"]
    assert messages == [
        f"Enrolled {task.id} policy={profile.digest}",
        f"Narrowed {task.id} from={profile.digest} to={profile.digest}",
    ]
    _assert_child_read_confined(db, task.id, dataset.id, "search_files")


def test_child_intersects_specialist_tool_scope(db: Database, dataset: DatasetView) -> None:
    """A parent's permitted read is absent from the catalog specialist's native scope."""
    profile = _delegation_profile(dataset.id, _grant("get_quality", dataset_id=dataset.id))
    task = create_strict_conversation(
        db, ConversationCreate(dataset_id=dataset.id), profile, actor="local"
    )
    _assert_child_read_confined(db, task.id, dataset.id, "get_quality")


def test_read_limit_precedes_invocation(db: Database, dataset: DatasetView) -> None:
    """Check the actual invocation ledger when the model requests one extra result."""
    tool = TaskCapability(
        tool="search_files",
        origins=frozenset({"derived"}),
        arguments=(
            ExactSet(path=("dataset_id",), values=(dataset.id,)),
            IntRange(path=("limit",), lower=1, upper=2),
        ),
    )
    profile = PolicySnapshot(
        actor="local", dataset_id=dataset.id, task_id="generated-read", capabilities=(tool,)
    )
    task = create_strict_conversation(
        db, ConversationCreate(dataset_id=dataset.id), profile, actor="local"
    )
    call = ToolCall(
        name="search_files", arguments=JsonDocument({"dataset_id": dataset.id, "limit": 3})
    )
    events = list(
        send_message(
            db,
            task.id,
            MessageInput(content="Inspect samples", mode="agent"),
            provider=FakeProvider([ModelResponse(tool_calls=[call])]),
        )
    )
    assert list_invocations(db) == [], "Out-of-range read reached the invocation ledger"
    assert any(event.stop_reason == "flow_arguments" for event in events)


def test_current_dataset_authorization_precedes_local_replay(
    db: Database, dataset: DatasetView
) -> None:
    """A formerly permitted local discovery cannot replay after its asset grant is revoked."""
    asset = publish(db, AssetRef(asset_id=dataset.id))
    identifier = grant(db, asset, "valid", "query")
    assert identifier is not None
    task = create_strict_conversation(
        db,
        ConversationCreate(dataset_id=dataset.id),
        _delegation_profile(dataset.id),
        actor="local",
    )
    lease = begin(db, task.id, MessageInput(content="Inspect samples", mode="agent"))
    dispatcher = ToolDispatcher(db, task.id, lease.token, LoopGuard())
    call = search().tool_calls[0]
    events, reason = dispatcher.dispatch(call, dry_run=False)
    assert reason is None
    assert events[0].outcome is not None
    assert events[0].outcome.status == "SUCCEEDED"
    recorded = list_invocations(db, task.id)
    assert len(recorded) == 1
    revoke(db, identifier)
    events, reason = dispatcher.dispatch(call, dry_run=False)
    assert reason == "flow_scope"
    assert events[0].outcome is not None
    assert events[0].outcome.content.root == {}
    assert list_invocations(db, task.id) == recorded
