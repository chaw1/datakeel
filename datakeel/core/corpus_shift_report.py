# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Public receipt and machine-readable report of a completed two-snapshot comparison."""

from typing import Literal

from datakeel.core.corpus_shift import PublicSlug, Sha256, ShiftConfig, ShiftFileReceipt
from datakeel.core.corpus_shift_metrics import Count, ShiftComparison, ShiftStatistics, ShiftWitness
from datakeel.core.models import BoundaryModel


class ShiftReceipt(BoundaryModel):
    """Identify a manifest by its exact bytes and its validated local input revisions."""

    manifest_sha256: Sha256
    version: PublicSlug
    generation: PublicSlug
    parent_sha256: Sha256 | None
    policy: PublicSlug
    categories: tuple[PublicSlug, ...]
    files: tuple[ShiftFileReceipt, ...]


class ShiftSnapshot(BoundaryModel):
    """Bind a reproducible scan to the manifest and generation it actually measured."""

    receipt: ShiftReceipt
    statistics: ShiftStatistics
    scratch_bytes: Count


class ShiftLineage(BoundaryModel):
    """Compare the candidate parent and policy declarations to the fixed reference."""

    parent_status: Literal["matches_reference", "missing_parent", "different_parent"]
    policy_status: Literal["unchanged", "changed", "unknown"]


class ShiftGroupComparison(BoundaryModel):
    """Compare both sides of one source or source/language/task stratum."""

    source: PublicSlug
    language: PublicSlug | None = None
    task: PublicSlug | None = None
    comparison: ShiftComparison


class ShiftReview(ShiftWitness):
    """Identify a changed public bucket and a shareable local review reference."""

    scope: Literal["source", "source_language_task", "global"]
    side: Literal["reference", "candidate"]
    reason: Literal["disappeared_minority", "disappeared", "introduced", "distribution_change"]


class ShiftReport(BoundaryModel):
    """Freeze the rule version, full-scan weighting, receipts and selected review evidence."""

    rule_version: Literal["corpus-shift-v1"] = "corpus-shift-v1"
    sampling: Literal["full_census"] = "full_census"
    complete: Literal[True] = True
    config: ShiftConfig
    reference: ShiftSnapshot
    candidate: ShiftSnapshot
    lineage: ShiftLineage
    global_comparison: ShiftComparison
    groups: tuple[ShiftGroupComparison, ...]
    witnesses: tuple[ShiftReview, ...]
