# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Bind trusted, process-local policy authority to durable strict conversation IDs."""

from __future__ import annotations

from contextlib import nullcontext
from logging import getLogger
from os import getpid
from threading import RLock
from typing import TYPE_CHECKING
from weakref import WeakValueDictionary

from datakeel.core.errors import ValidationError
from datakeel.core.flow_policy_models import ResourceRevision, ValueOrigin
from datakeel.core.models import new_id, utcnow
from datakeel.flow_security.policy import check_call, intersect_policy

if TYPE_CHECKING:
    from collections.abc import Iterable
    from contextlib import AbstractContextManager

    from datakeel.core.agent_models import Conversation, ToolCall
    from datakeel.core.flow_policy_models import JsonValue, PolicySnapshot
    from datakeel.core.models import AssetRef

FILE_WRITES = frozenset({"quarantine_files", "unquarantine_files"})
_DATASET_READS = frozenset({"get_quality", "get_report", "search_files"})
_EFFECTS = FILE_WRITES | {"write_memory", "delegate_agent"}
_SUPPORTED = _EFFECTS | _DATASET_READS | {"tool_search"}
_PREFIX = "flow-"
_live: WeakValueDictionary[str, StrictTask] = WeakValueDictionary()
_registry_lock = RLock()


class StrictTask:
    """Keep this owner handle alive while the trusted embedding runs the task."""

    def __init__(self, snapshot: PolicySnapshot, *, actor: str, dataset_id: str | None) -> None:
        """Mint a fresh server identity. A lost identity cannot be re-enrolled."""
        if snapshot.actor != actor or snapshot.dataset_id != dataset_id:
            msg = "flow_binding"
            raise ValidationError(msg)
        self._id = _PREFIX + new_id()
        self._snapshot = snapshot
        self.process = getpid()
        self.lock = RLock()
        with _registry_lock:
            _live[self._id] = self

    @property
    def id(self) -> str:
        """Return the durable conversation ID carrying strict-mode membership."""
        return self._id

    @property
    def snapshot(self) -> PolicySnapshot:
        """Return the current immutable policy for inspection."""
        with self.lock:
            return self._snapshot

    def narrow(self, proposal: PolicySnapshot) -> PolicySnapshot:
        """Linearize every automatic update against local effect execution."""
        with self.lock:
            previous = self._snapshot.digest
            self._snapshot = intersect_policy(self._snapshot, proposal)
            getLogger("datakeel.flow_security").info(
                "Narrowed %s from=%s to=%s", self.id, previous, self._snapshot.digest
            )
            return self._snapshot


class DispatchGuard:
    """Project server-owned conversation metadata into a scoped policy check."""

    def __init__(self, conversation: Conversation, actor: str) -> None:
        """Recover only from the root identity and server-side policy authority."""
        root = conversation.root_conversation_id or conversation.id
        self.strict = root.startswith(_PREFIX)
        with _registry_lock:
            self.task = _live.get(root) if self.strict else None
        self.actor, self.dataset_id = actor, conversation.config.dataset_id
        self.session_id = conversation.id
        self._tools = conversation.allowed_tools
        observed = (
            conversation.parent_conversation_id is not None
            or bool(conversation.memory_sources)
            or any(m.role == "tool" and m.name != "tool_search" for m in conversation.messages)
        )
        self._origin = ValueOrigin(
            trust="derived",
            sources=frozenset({"agent"}),
            allowed_sinks=_SUPPORTED - _EFFECTS if observed else _SUPPORTED,
        )

    def effect_lock(self) -> AbstractContextManager[object]:
        """Order immediate writes and final execution against trusted narrowing."""
        return self.task.lock if self.task and self.task.process == getpid() else nullcontext()

    def _current(self) -> PolicySnapshot | None:
        if self.task is None or self.task.process != getpid():
            return None
        snapshot = self.task.snapshot
        if self._tools is None:
            return snapshot
        child_tools = set(self._tools) | {"tool_search"}
        child = snapshot.model_copy(
            update={
                "capabilities": tuple(c for c in snapshot.capabilities if c.tool in child_tools)
            }
        )
        return intersect_policy(snapshot, child)

    def denial(self, call: ToolCall) -> str | None:
        """Return only stable reasons before touching a tool, receipt, or local shortcut."""
        if not self.strict:
            return None
        snapshot = self._current()
        if snapshot is None:
            return "flow_policy_unavailable"
        if call.name not in _SUPPORTED and snapshot.capability(call.name) is not None:
            return "flow_unsupported_tool"
        decision = check_call(
            snapshot, call, self._origin, actor=self.actor, dataset_id=self.dataset_id, now=utcnow()
        )
        if not decision.allowed:
            return decision.reason
        return self._scope_denial(snapshot, call)

    def _scope_denial(self, snapshot: PolicySnapshot, call: ToolCall) -> str | None:
        capability = snapshot.capability(call.name)
        if call.name in FILE_WRITES and (capability is None or not capability.targets):
            return "flow_manifest"
        arguments = call.arguments.root
        scope = arguments.get("selection") if call.name in FILE_WRITES else arguments
        if call.name in FILE_WRITES | _DATASET_READS | {"write_memory"} and (
            not isinstance(scope, dict) or scope.get("dataset_id") != self.dataset_id
        ):
            return "flow_dataset"
        if (
            call.name in FILE_WRITES
            and isinstance(scope, dict)
            and scope.get("object_type", "file") != "file"
        ):
            return "flow_manifest"
        return None

    def manifest_denial(
        self, call: ToolCall, objects: Iterable[tuple[AssetRef, str, JsonValue]], *, bound: bool
    ) -> str | None:
        """Require the current grant and the actual prepared file revisions under the lock."""
        if reason := self.denial(call):
            return reason
        snapshot = self._current()
        capability = snapshot.capability(call.name) if snapshot is not None else None
        if not bound or capability is None:
            return "flow_manifest"
        for ref, revision, dataset_id in objects:
            if (
                ref.asset_type != "file"
                or ref.namespace != "default"
                or dataset_id != self.dataset_id
                or ResourceRevision(id=ref.asset_id, revision=revision) not in capability.targets
            ):
                return "flow_manifest"
        return None
