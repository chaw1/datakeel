# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Frozen local prediction artifacts, annotation snapshots and review evidence."""

from math import fsum, isclose
from typing import Annotated, Literal, Self, cast

from pydantic import AfterValidator, BeforeValidator, Field, StrictBool, model_validator

from datakeel.core.models import BoundaryModel
from datakeel.core.vector_models import Digest

Identifier = Annotated[str, Field(strict=True, pattern=r"\S")]
Probability = Annotated[float, Field(strict=True, ge=0, le=1, allow_inf_nan=False)]
PredictorScope = Literal["group_specific", "global"]
PredictionProvenance = Literal["out_of_fold", "in_sample", "unknown"]
RankingMetric = Literal["self_confidence", "normalized_margin"]
EvidenceMode = Literal["group_oof", "global_heuristic", "insufficient_evidence"]
EvidenceReason = Literal[
    "missing_target",
    "missing_prediction",
    "stale_revision",
    "target_mismatch",
    "in_sample",
    "unknown_provenance",
    "missing_fold",
    "training_group_mismatch",
    "mixed_predictors",
    "missing_class",
    "small_class",
    "overlapping_thresholds",
    "multiclass",
    "global_predictor",
    "insufficient_folds",
    "shared_group_predictor",
]
_BINARY_CLASSES = 2
_SUM_TOLERANCE = 1e-8


def _distinct_classes(labels: tuple[str, ...]) -> tuple[str, ...]:
    if len(set(labels)) != len(labels):
        message = "class_order must name each class exactly once"
        raise ValueError(message)
    return labels


def _ordered_array(value: object) -> object:
    if isinstance(value, (tuple, list)):
        return cast("tuple[object, ...] | list[object]", value)
    message = "Class-indexed values must be ordered arrays"
    raise ValueError(message)


ClassOrder = Annotated[
    tuple[Identifier, ...],
    Field(min_length=_BINARY_CLASSES),
    BeforeValidator(_ordered_array),
    AfterValidator(_distinct_classes),
]
ClassProbabilities = Annotated[tuple[Probability, ...], BeforeValidator(_ordered_array)]


class PredictionTarget(BoundaryModel):
    """Identify a current, single-label sample in one explicitly supplied business group."""

    sample_id: Identifier
    content_revision: Digest
    group: Identifier
    observed_label: Identifier


class PredictionRow(PredictionTarget):
    """Bind probability scores to the observed label, predictor and held-out fold."""

    probabilities: ClassProbabilities | None = None
    p1: Probability | None = None
    predictor_digest: Digest
    fold_id: Identifier | None = None
    provenance: PredictionProvenance
    training_group: Identifier | None = None

    @model_validator(mode="after")
    def validate_scores(self) -> Self:
        """Require exactly one representation and check the entire probability simplex."""
        if (self.probabilities is None) == (self.p1 is None):
            message = "Supply exactly one of probabilities and p1"
            raise ValueError(message)
        if self.probabilities is not None and (
            len(self.probabilities) < _BINARY_CLASSES
            or not isclose(fsum(self.probabilities), 1.0, rel_tol=0.0, abs_tol=_SUM_TOLERANCE)
        ):
            message = "probabilities must contain at least two values summing to one"
            raise ValueError(message)
        return self

    def distribution(self) -> tuple[float, ...]:
        """Return all class probabilities in the artifact's declared order."""
        if self.probabilities is not None:
            return self.probabilities
        if self.p1 is None:
            message = "Prediction has no score representation"
            raise ValueError(message)
        return (1.0 - self.p1, self.p1)


def _unique_samples(samples: tuple[PredictionTarget, ...]) -> None:
    if len({item.sample_id for item in samples}) != len(samples):
        message = "Each sample_id must occur exactly once"
        raise ValueError(message)


class PredictionArtifact(BoundaryModel):
    """Describe one versioned score artifact with a shared vocabulary and training scope."""

    schema_version: Literal["1"]
    class_order: ClassOrder
    predictor_scope: PredictorScope
    rows: tuple[PredictionRow, ...]

    @model_validator(mode="after")
    def validate_rows(self) -> Self:
        """Bind every observed label and score column to the same unambiguous class order."""
        _unique_samples(self.rows)
        classes = set(self.class_order)
        for row in self.rows:
            if row.observed_label not in classes:
                message = "observed_label is absent from class_order"
                raise ValueError(message)
            if len(row.distribution()) != len(classes):
                message = "Score dimensions must match class_order; p1 requires two classes"
                raise ValueError(message)
        return self


class PredictionSnapshot(BoundaryModel):
    """Supply independent current revisions, group memberships and labels for checking."""

    samples: tuple[PredictionTarget, ...]

    @model_validator(mode="after")
    def validate_samples(self) -> Self:
        """Prevent ambiguous joins against two current rows for the same sample."""
        _unique_samples(self.samples)
        return self


class RankingPolicy(BoundaryModel):
    """Choose a ranking metric and minimum observed support for each binary class."""

    metric: RankingMetric = "self_confidence"
    min_per_class: int = Field(default=3, ge=2, strict=True)


class RankedPrediction(BoundaryModel):
    """Attach two quality scores and one selected review priority to their exact input."""

    row: PredictionRow
    self_confidence: Probability
    normalized_margin: Probability
    suspicion: Probability
    provenance_issue: EvidenceReason | None
    threshold_conflict: StrictBool | None


class ExcludedPrediction(BoundaryModel):
    """Retain the input and reason for exclusion from scores and threshold estimation."""

    row: PredictionRow
    reason: EvidenceReason
    current_target: PredictionTarget | None


class GroupEvidence(BoundaryModel):
    """Record the support, usable method and observed-label means for a business group."""

    group: Identifier
    mode: EvidenceMode
    reasons: tuple[EvidenceReason, ...]
    negative_count: int = Field(ge=0, strict=True)
    positive_count: int = Field(ge=0, strict=True)
    negative_threshold: Probability | None
    positive_threshold: Probability | None

    @model_validator(mode="after")
    def validate_evidence(self) -> Self:
        """Require a reason for abstention and separated means for usable thresholds."""
        if self.mode == "insufficient_evidence":
            if not self.reasons:
                message = "Insufficient evidence requires a reason"
                raise ValueError(message)
        elif (
            self.negative_threshold is None
            or self.positive_threshold is None
            or self.negative_threshold >= self.positive_threshold
            or min(self.negative_count, self.positive_count) == 0
        ):
            message = "Usable thresholds require support in both classes and separated means"
            raise ValueError(message)
        return self


class PredictionRankingReport(BoundaryModel):
    """Return reproducible review evidence with the model class order and ranking policy."""

    schema_version: Literal["1"] = "1"
    class_order: ClassOrder
    predictor_scope: PredictorScope
    policy: RankingPolicy
    ranked: tuple[RankedPrediction, ...]
    excluded: tuple[ExcludedPrediction, ...]
    groups: tuple[GroupEvidence, ...]
    missing_prediction_ids: tuple[Identifier, ...] = ()
