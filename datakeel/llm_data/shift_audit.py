# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Orchestrate two offline censuses, their lineage receipts and the public comparison."""

from __future__ import annotations

from typing import TYPE_CHECKING

from datakeel.core.corpus_shift import ShiftFileReceipt
from datakeel.core.corpus_shift_metrics import ShiftPopulation, ShiftStatistics
from datakeel.core.corpus_shift_report import (
    ShiftGroupComparison,
    ShiftLineage,
    ShiftReceipt,
    ShiftReport,
    ShiftSnapshot,
)
from datakeel.llm_data.shift_manifest import check_comparability, load_manifest
from datakeel.llm_data.shift_review import select_witnesses
from datakeel.llm_data.shift_scan import scan_snapshot
from datakeel.quality.corpus_shift import compare_populations

if TYPE_CHECKING:
    from pathlib import Path

    from datakeel.core.corpus_shift import ShiftConfig
    from datakeel.core.corpus_shift_metrics import ShiftScan
    from datakeel.llm_data.shift_manifest import LoadedManifest

type _GroupKey = tuple[str, str, str]


def _snapshot(loaded: LoadedManifest, scan: ShiftScan) -> ShiftSnapshot:
    manifest = loaded.manifest
    files = (ShiftFileReceipt(**file.model_dump(exclude={"path"})) for file in manifest.files)
    receipt = ShiftReceipt(
        manifest_sha256=loaded.sha256,
        version=manifest.version,
        generation=manifest.generation,
        parent_sha256=manifest.parent_sha256,
        policy=manifest.policy,
        categories=tuple(sorted(manifest.categories)),
        files=tuple(sorted(files, key=lambda file: file.model_dump_json())),
    )
    return ShiftSnapshot(
        receipt=receipt,
        statistics=ShiftStatistics.from_scan(scan),
        scratch_bytes=scan.scratch_bytes,
    )


def _lineage(reference: ShiftReceipt, candidate: ShiftReceipt) -> ShiftLineage:
    parent = candidate.parent_sha256
    if parent is None:
        parent_status = "missing_parent"
    elif parent == reference.manifest_sha256:
        parent_status = "matches_reference"
    else:
        parent_status = "different_parent"
    if "unknown" in (reference.policy, candidate.policy):
        policy_status = "unknown"
    else:
        policy_status = "unchanged" if candidate.policy == reference.policy else "changed"
    return ShiftLineage(parent_status=parent_status, policy_status=policy_status)


def _groups(snapshot: ShiftSnapshot) -> dict[_GroupKey, ShiftPopulation]:
    return {
        (group.source, group.language or "", group.task or ""): group.population
        for group in snapshot.statistics.groups
    }


def _compare_groups(
    reference: ShiftSnapshot, candidate: ShiftSnapshot, minimum: int
) -> tuple[ShiftGroupComparison, ...]:
    left = _groups(reference)
    right = _groups(candidate)
    empty = ShiftPopulation()
    return tuple(
        ShiftGroupComparison(
            source=key[0],
            language=key[1] or None,
            task=key[2] or None,
            comparison=compare_populations(left.get(key, empty), right.get(key, empty), minimum),
        )
        for key in sorted(left.keys() | right.keys())
    )


def analyze_shift(reference: Path, candidate: Path, config: ShiftConfig) -> ShiftReport:
    """Compare captured manifests; fail atomically if any input, digest or budget is invalid."""
    left = load_manifest(reference)
    right = load_manifest(candidate)
    check_comparability(left.manifest, right.manifest)
    reference_scan = scan_snapshot(left.manifest, left.selections, config)
    candidate_scan = scan_snapshot(right.manifest, right.selections, config)
    baseline = _snapshot(left, reference_scan)
    current = _snapshot(right, candidate_scan)
    global_comparison = compare_populations(
        baseline.statistics.global_population,
        current.statistics.global_population,
        config.min_documents,
    )
    groups = _compare_groups(baseline, current, config.min_documents)
    return ShiftReport(
        config=config,
        reference=baseline,
        candidate=current,
        lineage=_lineage(baseline.receipt, current.receipt),
        global_comparison=global_comparison,
        groups=groups,
        witnesses=select_witnesses(reference_scan, candidate_scan, config.witness_limit),
    )
