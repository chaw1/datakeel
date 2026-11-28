# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Scan one digest-pinned snapshot, retaining only bounded histograms outside SQLite."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from datakeel.core.corpus_shift_metrics import (
    ShiftCell,
    ShiftCount,
    ShiftGroup,
    ShiftPopulation,
    ShiftScan,
    ShiftWitness,
)
from datakeel.llm_data.shift_rows import project_line
from datakeel.llm_data.shift_sources import open_regular, verified_rows
from datakeel.llm_data.shift_store import scratch_store

if TYPE_CHECKING:
    from datakeel.core.corpus_shift import ShiftConfig, ShiftFile, ShiftManifest
    from datakeel.llm_data.shift_rows import ShiftRow
    from datakeel.llm_data.shift_sources import ShardSelection
    from datakeel.llm_data.shift_store import ShiftStore

type _Scope = tuple[str, str, str]
_GLOBAL = ("", "", "")
_MISSING_LABELS = (
    "source",
    "category",
    "origin",
    "generator",
    "revision",
    "language",
    "task",
    "review_ref",
)


def _scopes(source: str, language: str, task: str) -> tuple[_Scope, _Scope, _Scope]:
    return _GLOBAL, (source, "", ""), (source, language, task)


@dataclass
class _Histogram:
    documents: Counter[str] = field(default_factory=Counter[str])
    clusters: Counter[str] = field(default_factory=Counter[str])

    def freeze(self) -> ShiftPopulation:
        return ShiftPopulation(
            cells=tuple(
                ShiftCell(category=c, documents=self.documents[c], clusters=self.clusters[c])
                for c in sorted(self.documents)
            ),
            independent_clusters=self.clusters.total(),
        )


def _counts(counter: Counter[str]) -> tuple[ShiftCount, ...]:
    return tuple(ShiftCount(label=name, count=n) for name, n in sorted(counter.items()))


class _Counts:
    def __init__(self, manifest: ShiftManifest, config: ShiftConfig) -> None:
        self.rows = 0
        self.groups: dict[_Scope, _Histogram] = {_GLOBAL: _Histogram()}
        for file in manifest.files:
            for scope in _scopes(file.source, file.language, file.task):
                self.groups.setdefault(scope, _Histogram())
        self.missing = Counter[str](dict.fromkeys(_MISSING_LABELS, 0))
        self.origins: Counter[str] = Counter()
        self.domains: Counter[str] = Counter()
        self.collect_witnesses = config.witness_limit > 0
        self.witnesses: dict[tuple[str, str, str, str], str] = {}

    def document(self, row: ShiftRow, file: ShiftFile) -> None:
        for scope in _scopes(file.source, file.language, file.task):
            self.groups[scope].documents[row.category] += 1
        self.origins[file.origin] += 1
        for label, count in row.domains:
            self.domains[label] += count
        for key in ("source", "origin", "generator", "revision", "language", "task"):
            self.missing[key] += getattr(file, key) == "unknown"
        self.missing["category"] += row.category == "unknown"
        self.missing["review_ref"] += row.review_ref is None
        if self.collect_witnesses and row.review_ref is not None:
            key = (file.source, file.language, file.task, row.category)
            self.witnesses[key] = min(self.witnesses.get(key, row.review_ref), row.review_ref)

    def finish(self, store: ShiftStore) -> ShiftScan:
        prior: bytes | None = None
        credited: set[_Scope] = set()
        for member in store.members():
            if member.cluster != prior:
                prior = member.cluster
                credited.clear()
            for scope in _scopes(member.source, member.language, member.task):
                if scope not in credited:
                    self.groups[scope].clusters[member.category] += 1
                    credited.add(scope)
        return ShiftScan(
            rows=self.rows,
            global_population=self.groups[_GLOBAL].freeze(),
            groups=tuple(
                ShiftGroup(source=s, language=lang or None, task=t or None, population=h.freeze())
                for (s, lang, t), h in sorted(self.groups.items())
                if s
            ),
            domains=_counts(self.domains),
            missing=_counts(self.missing),
            origins=_counts(self.origins),
            witnesses=tuple(
                ShiftWitness(source=s, language=lang, task=t, category=c, review_ref=ref)
                for (s, lang, t, c), ref in sorted(self.witnesses.items())
            ),
            scratch_bytes=store.size_bytes(),
        )


def scan_snapshot(
    manifest: ShiftManifest, selections: tuple[ShardSelection, ...], config: ShiftConfig
) -> ShiftScan:
    """Count the exact data stream declared by a validated manifest using one private index."""
    counts = _Counts(manifest, config)
    categories = frozenset(manifest.categories)
    with scratch_store(config.max_scratch_bytes) as store:
        for file, selection in zip(manifest.files, selections, strict=True):
            with open_regular(selection.path, selection.identity) as stream:
                for raw in verified_rows(stream, file.sha256):
                    counts.rows += 1
                    row = project_line(raw, file, categories)
                    if store.insert(row, file):
                        counts.document(row, file)
        return counts.finish(store)
