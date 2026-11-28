# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Join local predictions to current review targets and rank them deterministically."""

from collections import defaultdict
from math import fsum

from datakeel.annotation_qa.prediction.thresholds import (
    assess_group,
    provenance_issue,
    threshold_conflict,
)
from datakeel.core.annotation_prediction_models import (
    EvidenceReason,
    ExcludedPrediction,
    GroupEvidence,
    PredictionArtifact,
    PredictionRankingReport,
    PredictionRow,
    PredictionSnapshot,
    PredictionTarget,
    RankedPrediction,
    RankingPolicy,
)

_BINARY_CLASSES = 2


def _exclusion(row: PredictionRow, target: PredictionTarget | None) -> EvidenceReason | None:
    if target is None:
        return "missing_target"
    if row.content_revision != target.content_revision:
        return "stale_revision"
    if row.group != target.group or row.observed_label != target.observed_label:
        return "target_mismatch"
    return None


def _partition(
    artifact: PredictionArtifact, snapshot: PredictionSnapshot
) -> tuple[dict[str, list[PredictionRow]], tuple[ExcludedPrediction, ...]]:
    targets = {target.sample_id: target for target in snapshot.samples}
    groups: dict[str, list[PredictionRow]] = defaultdict(list)
    excluded: list[ExcludedPrediction] = []
    for row in sorted(artifact.rows, key=lambda item: item.sample_id):
        target = targets.get(row.sample_id)
        reason = _exclusion(row, target)
        if reason is None:
            groups[row.group].append(row)
        else:
            excluded.append(ExcludedPrediction(row=row, current_target=target, reason=reason))
    return groups, tuple(excluded)


def _conflicting_digests(
    groups: dict[str, list[PredictionRow]], artifact: PredictionArtifact
) -> frozenset[str]:
    training_groups: dict[str, set[str]] = defaultdict(set)
    eligible_digests: set[str] = set()
    for rows in groups.values():
        for row in rows:
            if row.training_group is not None:
                training_groups[row.predictor_digest].add(row.training_group)
            if provenance_issue(row, artifact.predictor_scope) is None:
                eligible_digests.add(row.predictor_digest)
    if artifact.predictor_scope == "global":
        if len(eligible_digests) > 1:
            return frozenset(eligible_digests)
        return frozenset(eligible_digests.intersection(training_groups))
    return frozenset(digest for digest, names in training_groups.items() if len(names) > 1)


def _quality_scores(
    row: PredictionRow, index: int, policy: RankingPolicy
) -> tuple[float, float, float]:
    distribution = row.distribution()
    confidence = distribution[index]
    if len(distribution) == _BINARY_CLASSES:
        negative, positive = distribution
        if negative == 1 - positive or positive == 1 - negative:
            # Keep the supplied small tail when its complement rounds to exactly one.
            return confidence, confidence, distribution[1 - index]
    rival = max(value for i, value in enumerate(distribution) if i != index)
    margin = fsum((1.0, confidence, -rival)) / 2
    suspicion = (
        1 - confidence
        if policy.metric == "self_confidence"
        else (fsum((1.0, -confidence, rival)) / 2)
    )
    return confidence, margin, suspicion


def _score(
    row: PredictionRow,
    index: int,
    group: GroupEvidence,
    artifact: PredictionArtifact,
    policy: RankingPolicy,
) -> RankedPrediction:
    confidence, margin, suspicion = _quality_scores(row, index, policy)
    issue = provenance_issue(row, artifact.predictor_scope)
    return RankedPrediction(
        row=row,
        self_confidence=confidence,
        normalized_margin=margin,
        suspicion=suspicion,
        provenance_issue=issue,
        threshold_conflict=threshold_conflict(row, group, artifact.class_order)
        if issue is None
        else None,
    )


def rank_predictions(
    artifact: PredictionArtifact, snapshot: PredictionSnapshot, policy: RankingPolicy | None = None
) -> PredictionRankingReport:
    """Score current matching rows and describe independent binary evidence for each group.

    The caller supplies the current snapshot separately from the prediction producer.
    Rows absent from it or bound to a different revision, group or label cannot
    contribute a score or affect a threshold.
    """
    policy = policy or RankingPolicy()
    groups, excluded = _partition(artifact, snapshot)
    conflicts = _conflicting_digests(groups, artifact)
    coverage_issues: dict[str, set[EvidenceReason]] = defaultdict(set)
    for entry in excluded:
        coverage_issues[entry.row.group].add(entry.reason)
        if entry.current_target is not None:
            coverage_issues[entry.current_target.group].add(entry.reason)
    supplied = {row.sample_id for row in artifact.rows}
    missing = [target for target in snapshot.samples if target.sample_id not in supplied]
    for target in missing:
        coverage_issues[target.group].add("missing_prediction")

    evidence: list[GroupEvidence] = []
    ranked: list[RankedPrediction] = []
    label_index = {label: i for i, label in enumerate(artifact.class_order)}
    for group in sorted(groups.keys() | coverage_issues.keys()):
        rows = groups.get(group, [])
        result = assess_group(group, tuple(rows), artifact, policy, conflicts)
        if group in coverage_issues:
            reasons = tuple(sorted(set(result.reasons) | coverage_issues[group]))
            result = result.model_copy(update={"reasons": reasons})
        evidence.append(result)
        ranked.extend(
            _score(row, label_index[row.observed_label], result, artifact, policy) for row in rows
        )

    def priority(item: RankedPrediction) -> tuple[float, float, str]:
        quality = (
            item.self_confidence if policy.metric == "self_confidence" else item.normalized_margin
        )
        return -item.suspicion, quality, item.row.sample_id

    return PredictionRankingReport(
        class_order=artifact.class_order,
        predictor_scope=artifact.predictor_scope,
        policy=policy,
        ranked=tuple(sorted(ranked, key=priority)),
        excluded=excluded,
        groups=tuple(evidence),
        missing_prediction_ids=tuple(sorted(target.sample_id for target in missing)),
    )
