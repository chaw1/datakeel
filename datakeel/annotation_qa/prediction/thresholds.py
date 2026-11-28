# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Assess binary observed labels against opposite-class confidence within a declared group."""

from __future__ import annotations

from statistics import mean
from typing import TYPE_CHECKING

from datakeel.core.annotation_prediction_models import GroupEvidence

if TYPE_CHECKING:
    from datakeel.core.annotation_prediction_models import (
        EvidenceMode,
        EvidenceReason,
        PredictionArtifact,
        PredictionRow,
        PredictorScope,
        RankingPolicy,
    )

_BINARY_CLASSES = 2
_MINIMUM_FOLDS = 2


def provenance_issue(row: PredictionRow, scope: PredictorScope) -> EvidenceReason | None:
    """Return the primary reason a fresh prediction cannot contribute to a threshold."""
    if row.provenance == "in_sample":
        return "in_sample"
    if row.provenance == "unknown":
        return "unknown_provenance"
    if row.fold_id is None:
        return "missing_fold"
    expected_group = row.group if scope == "group_specific" else None
    if row.training_group != expected_group:
        return "training_group_mismatch"
    return None


def _cohort_issues(
    eligible: list[PredictionRow],
    counts: tuple[int, int],
    min_per_class: int,
    scope: PredictorScope,
    shared_digests: frozenset[str],
) -> set[EvidenceReason]:
    issues: set[EvidenceReason] = set()
    if min(counts) == 0:
        issues.add("missing_class")
    elif min(counts) < min_per_class:
        issues.add("small_class")
    if len({row.fold_id for row in eligible}) < _MINIMUM_FOLDS:
        issues.add("insufficient_folds")
    digests = {row.predictor_digest for row in eligible}
    if len(digests) > 1 or (scope == "global" and digests & shared_digests):
        issues.add("mixed_predictors")
    if scope == "group_specific" and digests & shared_digests:
        issues.add("shared_group_predictor")
    return issues


def assess_group(
    group: str,
    rows: tuple[PredictionRow, ...],
    artifact: PredictionArtifact,
    policy: RankingPolicy,
    shared_digests: frozenset[str],
) -> GroupEvidence:
    """Estimate the two class-conditional means from fresh, eligible predictions only."""
    scope = artifact.predictor_scope
    notes: set[EvidenceReason] = set()
    eligible: list[PredictionRow] = []
    for row in rows:
        issue = provenance_issue(row, scope)
        if issue is None:
            eligible.append(row)
        else:
            notes.add(issue)
    if scope == "global":
        notes.add("global_predictor")
    if len(artifact.class_order) != _BINARY_CLASSES:
        notes.add("multiclass")
        return GroupEvidence(
            group=group,
            mode="insufficient_evidence",
            reasons=tuple(sorted(notes)),
            negative_count=0,
            positive_count=0,
            negative_threshold=None,
            positive_threshold=None,
        )
    negatives: list[float] = []
    positives: list[float] = []
    for row in eligible:
        scores = positives if row.observed_label == artifact.class_order[1] else negatives
        scores.append(row.distribution()[1])
    counts = (len(negatives), len(positives))
    issues = _cohort_issues(eligible, counts, policy.min_per_class, scope, shared_digests)
    negative = positive = None
    mode: EvidenceMode = "insufficient_evidence"
    if not issues:
        # mean rounds once, so equal constant scores stay equal even with unequal counts.
        negative, positive = mean(negatives), mean(positives)
        if negative >= positive:
            issues.add("overlapping_thresholds")
        else:
            mode = "group_oof" if scope == "group_specific" else "global_heuristic"
    return GroupEvidence(
        group=group,
        mode=mode,
        reasons=tuple(sorted(notes | issues)),
        negative_count=counts[0],
        positive_count=counts[1],
        negative_threshold=negative,
        positive_threshold=positive,
    )


def threshold_conflict(
    row: PredictionRow, evidence: GroupEvidence, class_order: tuple[str, ...]
) -> bool | None:
    """Compare an eligible row against its group's usable, inclusive opposite threshold."""
    negative, positive = evidence.negative_threshold, evidence.positive_threshold
    if evidence.mode == "insufficient_evidence" or negative is None or positive is None:
        return None
    p1 = row.distribution()[1]
    return p1 <= negative if row.observed_label == class_order[1] else p1 >= positive
