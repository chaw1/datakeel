# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Deterministic scope-preserving consolidation with archived provenance."""

import unicodedata
from datetime import datetime
from functools import cache

from datakeel.core.memory_models import MemoryEntry, MemoryPolicy
from datakeel.core.models import BoundaryModel
from datakeel.memory.conflict_veto import ConflictVeto
from datakeel.memory.retrieval import refreshed

SIMILARITY_THRESHOLD = 0.8


class MergeConflict(BoundaryModel):
    """Identify a rejected pair without repeating its memory content."""

    left_id: str
    right_id: str
    reason: str


class ConsolidationResult(BoundaryModel):
    """Expose encountered vetoes alongside the final entry projections."""

    entries: tuple[MemoryEntry, ...]
    conflicts: tuple[MergeConflict, ...]


def normalize(text: str) -> str:
    """Fold width, case and repeated whitespace while preserving factual punctuation."""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _bigrams(text: str) -> set[str]:
    return {text[index : index + 2] for index in range(len(text) - 1)}


def _merge(winner: MemoryEntry, other: MemoryEntry, now: datetime) -> MemoryEntry:
    used = [item for item in (winner.last_used_at, other.last_used_at) if item is not None]
    strength = max(winner.current_strength, other.current_strength)
    return winner.model_copy(
        update={
            "strength": strength,
            "current_strength": strength,
            "reinforced_at": now,
            "last_used_at": max(used) if used else None,
            "source_conversation_ids": sorted(
                set(winner.source_conversation_ids + other.source_conversation_ids)
            ),
            "source_memory_ids": sorted(
                set(winner.source_memory_ids + other.source_memory_ids + [other.id])
            ),
        }
    )


def consolidate(
    entries: list[MemoryEntry], now: datetime, policy: MemoryPolicy
) -> list[MemoryEntry]:
    """Merge exact then similar memories, preserving the strongest representative and sources."""
    return _consolidate(entries, now, policy, None)


def consolidate_with_report(
    entries: list[MemoryEntry], now: datetime, policy: MemoryPolicy
) -> ConsolidationResult:
    """Run the same consolidation while collecting ID-only explanations for vetoes."""
    conflicts: list[MergeConflict] = []
    result = _consolidate(entries, now, policy, conflicts)
    return ConsolidationResult(entries=tuple(result), conflicts=tuple(conflicts))


class _Matcher:
    def __init__(self) -> None:
        self.normalize = cache(normalize)
        self.bigrams = cache(_bigrams)
        self.veto = ConflictVeto()

    def _similar(self, first: MemoryEntry, second: MemoryEntry, *, exact: bool) -> bool:
        if first.dataset_id != second.dataset_id:
            return False
        left, right = self.normalize(first.content), self.normalize(second.content)
        if left == right:
            return exact
        if exact:
            return False
        left_pairs, right_pairs = self.bigrams(left), self.bigrams(right)
        union = left_pairs | right_pairs
        return bool(union) and len(left_pairs & right_pairs) / len(union) >= SIMILARITY_THRESHOLD

    def match(
        self,
        kept: list[MemoryEntry],
        entry: MemoryEntry,
        conflicts: list[MergeConflict] | None,
        *,
        exact: bool,
    ) -> MemoryEntry | None:
        for item in kept:
            if self._similar(item, entry, exact=exact):
                reason = self.veto.reason(item, entry)
                if reason is None:
                    return item
                if conflicts is not None:
                    conflicts.append(
                        MergeConflict(left_id=item.id, right_id=entry.id, reason=reason)
                    )
        return None


def _consolidate(
    entries: list[MemoryEntry],
    now: datetime,
    policy: MemoryPolicy,
    conflicts: list[MergeConflict] | None,
) -> list[MemoryEntry]:
    result = {item.id: refreshed(item, now, policy) for item in entries}
    active = [item for item in result.values() if not item.archived]
    if len(active) <= policy.max_entries:
        return list(result.values())
    matcher = _Matcher()
    for exact in (True, False):
        kept: list[MemoryEntry] = []
        for entry in sorted(active, key=lambda item: (-item.current_strength, item.id)):
            match = matcher.match(kept, entry, conflicts, exact=exact)
            if match is None:
                kept.append(entry)
                continue
            merged = _merge(match, entry, now)
            kept[kept.index(match)] = merged
            result[merged.id] = merged
            result[entry.id] = entry.model_copy(update={"archived": True})
        active = kept
    retained = sorted(active, key=lambda item: (-item.current_strength, item.id))
    for entry in retained[policy.max_entries :]:
        result[entry.id] = entry.model_copy(update={"archived": True})
    return sorted(result.values(), key=lambda item: item.id)


def deletion_ids(entries: list[MemoryEntry], identifier: str) -> set[str]:
    """Collect a deleted representative and its recursively archived provenance only."""
    indexed = {entry.id: entry for entry in entries}
    selected: set[str] = set()
    pending = [identifier]
    while pending:
        current = pending.pop()
        if current in selected or current not in indexed:
            continue
        selected.add(current)
        pending.extend(
            source
            for source in indexed[current].source_memory_ids
            if source in indexed and indexed[source].archived
        )
    return selected
