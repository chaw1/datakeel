# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Offline BM25 retrieval, lazy decay and bounded data-only serialization."""

import json
import math
from collections import Counter
from datetime import datetime

from datakeel.core.context_tokens import estimate_tokens
from datakeel.core.envelopes import MARKER
from datakeel.core.memory_models import MemoryEntry, MemoryPolicy, MemorySelection
from datakeel.memory.retention import RetentionState, decayed_strength
from datakeel.memory.synonyms import expanded_tokens
from datakeel.memory.tokenization import tokenize as _tokenize

TOP_K = 3
SEGMENT_LIMIT = 1200
SEGMENT_OVERHEAD = 16
MINIMUM_OVERLAP = 2


def tokenize(text: str) -> list[str]:
    """Keep the public literal tokenizer independent of bilingual expansion."""
    return _tokenize(text)


def current_strength(
    entry: MemoryEntry,
    now: datetime,
    policy: MemoryPolicy,
    *,
    retention: RetentionState | None = None,
) -> float:
    """Read the explicit decay segment when supplied, or the entry's original half-life."""
    if retention is None:
        return decayed_strength(entry.strength, entry.reinforced_at, now, policy.half_life_days)
    if retention.memory_id != entry.id:
        msg = "Retention state belongs to a different memory"
        raise ValueError(msg)
    return retention.strength_at(now)


def refreshed(
    entry: MemoryEntry,
    now: datetime,
    policy: MemoryPolicy,
    *,
    retention: RetentionState | None = None,
) -> MemoryEntry:
    """Compute the ranking weight while preserving the stored entry and its provenance."""
    strength = current_strength(entry, now, policy, retention=retention)
    return entry.model_copy(update={"current_strength": strength})


def reinforced(entry: MemoryEntry, now: datetime, policy: MemoryPolicy) -> MemoryEntry:
    """Increase only a selected entry, restarting its half-life at the injected clock."""
    strength = min(3.0, current_strength(entry, now, policy) + 0.5)
    return entry.model_copy(
        update={
            "strength": strength,
            "current_strength": strength,
            "reinforced_at": now,
            "last_used_at": now,
        }
    )


def _score(query: set[str], tokens: Counter[str], corpus: list[Counter[str]]) -> float:
    average = sum(sum(item.values()) for item in corpus) / len(corpus)
    length = sum(tokens.values())
    result = 0.0
    for token in sorted(query.intersection(tokens)):
        frequency = tokens[token]
        documents = sum(token in item for item in corpus)
        idf = math.log(1 + (len(corpus) - documents + 0.5) / (documents + 0.5))
        result += idf * frequency * 2.2 / (frequency + 1.2 * (0.25 + 0.75 * length / average))
    return result


def _serialize(entries: list[MemoryEntry]) -> str:
    return json.dumps(
        [MARKER, "memory", [[item.id, item.content] for item in entries]],
        ensure_ascii=False,
        separators=(",", ":"),
    )


def search_entries(entries: list[MemoryEntry], query: str) -> list[MemoryEntry]:
    """Browse all matches using strength-weighted BM25 plus a literal-match bonus."""
    literal = query.strip().casefold()
    if not literal:
        return entries
    corpus = [Counter(expanded_tokens(item.content)) for item in entries]
    query_tokens = set(expanded_tokens(literal))
    ranked: list[tuple[float, float, str, MemoryEntry]] = []
    for entry, tokens in zip(entries, corpus, strict=True):
        substring = literal in entry.content.casefold()
        if not substring and not query_tokens.intersection(tokens):
            continue
        score = (_score(query_tokens, tokens, corpus) + float(substring)) * entry.current_strength
        last_used = entry.last_used_at.timestamp() if entry.last_used_at else -math.inf
        ranked.append((-score, -last_used, entry.id, entry))
    return [item[3] for item in sorted(ranked)]


def select_entries(entries: list[MemoryEntry], query: str) -> MemorySelection:
    """Rank by BM25 times current strength, then recency and stable identity."""
    # A one-word alias such as Eastern must not manufacture two-token evidence.
    if len(set(tokenize(query))) < MINIMUM_OVERLAP:
        return MemorySelection()
    active = [item for item in entries if not item.archived]
    corpus = [Counter(expanded_tokens(item.content)) for item in active]
    query_tokens = set(expanded_tokens(query))
    ranked: list[tuple[float, float, str, MemoryEntry]] = []
    for entry, tokens in zip(active, corpus, strict=True):
        if len(query_tokens.intersection(tokens)) < MINIMUM_OVERLAP:
            continue
        score = _score(query_tokens, tokens, corpus) * entry.current_strength
        if score > 0:
            last_used = entry.last_used_at.timestamp() if entry.last_used_at else -math.inf
            ranked.append((-score, -last_used, entry.id, entry))
    selected = [item[3] for item in sorted(ranked)[:TOP_K]]
    while selected and estimate_tokens(_serialize(selected)) + SEGMENT_OVERHEAD > SEGMENT_LIMIT:
        selected.pop()
    return MemorySelection(entries=selected, text=_serialize(selected) if selected else "")
