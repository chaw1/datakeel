# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Explicit memory operations with shared redaction and an injectable business clock."""

from collections.abc import Callable
from datetime import datetime
from typing import TypedDict, Unpack

from datakeel.core.memory_models import (
    MemoryCreate,
    MemoryDeletion,
    MemoryEntry,
    MemoryPolicy,
    MemoryReadOptions,
    MemorySelection,
    MemoryUpdate,
    MemoryUseScope,
)
from datakeel.core.models import utcnow
from datakeel.core.pii import redact_pii
from datakeel.memory.retention import RetentionState
from datakeel.memory.retrieval import refreshed, search_entries, select_entries
from datakeel.storage import memory_store
from datakeel.storage.database import Database


class _MemorySelectionKeywords(TypedDict, total=False):
    actor: str
    retention: tuple[RetentionState, ...]


class _MemoryReadKeywords(_MemorySelectionKeywords, total=False):
    include_archived: bool
    record: bool


def create_memory(
    db: Database,
    request: MemoryCreate,
    *,
    clock: Callable[[], datetime] = utcnow,
    policy: MemoryPolicy | None = None,
    actor: str = "local",
) -> MemoryEntry:
    """Redact shared privacy classes before any memory content is persisted."""
    content = redact_pii(request.content, replacement="[REDACTED]")
    return memory_store.create(
        db,
        request.model_copy(update={"content": content}),
        clock(),
        policy or MemoryPolicy(),
        actor=actor,
    )


def list_memories(
    db: Database,
    dataset_id: str | None = None,
    *,
    query: str | None = None,
    clock: Callable[[], datetime] = utcnow,
    policy: MemoryPolicy | None = None,
    **options: Unpack[_MemoryReadKeywords],
) -> list[MemoryEntry]:
    """Browse visible entries with optional per-memory retention weights."""
    read_options = MemoryReadOptions(
        actor=options.get("actor", "local"),
        include_archived=options.get("include_archived", False),
        record=options.get("record", True),
    )
    states = options.get("retention", ())
    by_id = {state.memory_id: state for state in states}
    if len(by_id) != len(states):
        msg = "Provide one retention state per memory"
        raise ValueError(msg)
    now = clock()
    policy = policy or MemoryPolicy()
    entries = memory_store.list_entries(db, dataset_id, now, policy, options=read_options)
    if by_id:
        entries = [
            refreshed(entry, now, policy, retention=by_id[entry.id]) if entry.id in by_id else entry
            for entry in entries
        ]
    return search_entries(entries, query) if query else entries


def update_memory(
    db: Database,
    identifier: str,
    request: MemoryUpdate,
    *,
    clock: Callable[[], datetime] = utcnow,
    policy: MemoryPolicy | None = None,
    actor: str = "local",
) -> MemoryEntry:
    """Redact replacement content while preserving memory scope, strength and provenance."""
    content = redact_pii(request.content, replacement="[REDACTED]")
    return memory_store.update(
        db, identifier, content, clock(), policy or MemoryPolicy(), actor=actor
    )


def get_memory(
    db: Database,
    identifier: str,
    *,
    clock: Callable[[], datetime] = utcnow,
    policy: MemoryPolicy | None = None,
    actor: str = "local",
) -> MemoryEntry:
    """Read current strength and provenance for one memory identity."""
    return memory_store.get(db, identifier, clock(), policy or MemoryPolicy(), actor=actor)


def select_memories(
    db: Database,
    query: str,
    dataset_id: str | None = None,
    *,
    clock: Callable[[], datetime] = utcnow,
    policy: MemoryPolicy | None = None,
    **options: Unpack[_MemorySelectionKeywords],
) -> MemorySelection:
    """Apply optional retention weights to visible candidates before bounded BM25 selection."""
    actor = options.get("actor", "local")
    if not (states := options.get("retention")):
        return memory_store.select_memories(
            db, query, dataset_id, clock(), policy or MemoryPolicy(), actor=actor
        )
    entries = list_memories(
        db, dataset_id, clock=clock, policy=policy, actor=actor, retention=states, record=False
    )
    return select_entries(
        [entry for entry in entries if entry.dataset_id in {None, dataset_id}], query
    )


def reinforce_memories(
    db: Database,
    identifiers: list[str],
    *,
    clock: Callable[[], datetime] = utcnow,
    policy: MemoryPolicy | None = None,
    scope: MemoryUseScope | None = None,
    succeeded: bool = True,
) -> None:
    """Strengthen once per scoped question, skipping attempts explicitly marked as failed."""
    if succeeded:
        memory_store.reinforce(db, identifiers, clock(), policy or MemoryPolicy(), scope)


def retrieve(
    db: Database,
    query: str,
    dataset_id: str | None = None,
    *,
    clock: Callable[[], datetime] = utcnow,
    policy: MemoryPolicy | None = None,
    actor: str = "local",
) -> MemorySelection:
    """Select and reinforce with one clock sample for explicit non-model consumers."""
    now = clock()
    selected = memory_store.select_memories(
        db, query, dataset_id, now, policy or MemoryPolicy(), actor=actor
    )
    memory_store.reinforce(
        db, [item.id for item in selected.entries], now, policy or MemoryPolicy()
    )
    return selected


def delete_memory(
    db: Database, identifier: str, *, clock: Callable[[], datetime] = utcnow
) -> MemoryDeletion:
    """Hard-delete content and archived sources while retaining only audit identities."""
    return memory_store.delete(db, identifier, clock())


def list_deletions(db: Database) -> list[MemoryDeletion]:
    """List content-free evidence of explicit memory deletion."""
    return memory_store.list_audit(db)
