# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Frozen inputs, artifacts and reports for finite-label offline routing experiments."""

from decimal import MAX_EMAX, MIN_EMIN, Context, Decimal
from fractions import Fraction
from math import ceil, exp
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, model_validator

from datakeel.core.models import BoundaryModel

NONE = "NONE"
PAIRED_TIERS = 2
Name = Annotated[str, Field(min_length=1)]
Probability = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False, strict=True)]
Cost = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
NonnegativeFloat = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Logprob = Annotated[float, Field(le=0, allow_inf_nan=False, strict=True)]
ScoreMode = Literal["top_two_logprob", "feature_score"]
Families = Annotated[tuple[Name, ...], Field(min_length=1)]


class TierSpec(BoundaryModel):
    """Freeze model identity and the size of its black-box sample batch."""

    model: Name
    draws: int = Field(gt=0, strict=True)


class RoutingContext(BoundaryModel):
    """Bind the complete label space, ordered pool and prompt/sampler/scorer revision."""

    vocabulary: tuple[Name, ...] = Field(min_length=1)
    tiers: tuple[TierSpec, ...] = Field(min_length=1)
    revision: Name

    @model_validator(mode="after")
    def check_vocabulary(self) -> Self:
        """Give each workflow and the explicit no-route label exactly one position."""
        if NONE not in self.vocabulary or len(set(self.vocabulary)) != len(self.vocabulary):
            msg = "Frozen vocabulary must include NONE and contain no duplicate labels"
            raise ValueError(msg)
        return self


class TopTwoSignal(BoundaryModel):
    """Retain ordered natural log probabilities for two distinct tokens at each greedy step."""

    mode: Literal["top_two_logprob"] = "top_two_logprob"
    logprobs: tuple[tuple[Logprob, Logprob], ...] = Field(min_length=1)

    @model_validator(mode="after")
    def check_pairs(self) -> Self:
        """Reject inverted pairs or probabilities that cannot share a distribution."""
        if any(a < b or exp(a) + exp(b) > 1 + 1e-9 for a, b in self.logprobs):
            msg = "Top-two probabilities must be ordered and sum to at most one"
            raise ValueError(msg)
        return self


class FeatureSignal(BoundaryModel):
    """Supply a separately calibrated uncertainty feature, with larger values less certain."""

    mode: Literal["feature_score"] = "feature_score"
    score: Probability


class TierReplay(BoundaryModel):
    """Record the point prediction and draws, with the settled cost of the whole batch."""

    prediction: Name
    samples: tuple[Name, ...] = Field(min_length=1)
    cost: Cost
    point_cost: Cost | None = None
    signal: Annotated[FeatureSignal | TopTwoSignal, Field(discriminator="mode")] | None = None
    latency_ms: NonnegativeFloat | None = None
    tokens: int | None = Field(default=None, ge=0, strict=True)

    @model_validator(mode="after")
    def check_point_cost(self) -> Self:
        """Keep a separately metered point prediction within the recorded whole-batch spend."""
        if self.point_cost is not None and self.point_cost > self.cost:
            msg = "Point prediction cost cannot exceed the settled batch cost"
            raise ValueError(msg)
        return self


class ReplayInput(BoundaryModel):
    """Expose only inference-time evidence, without the target or a source-family hint."""

    context: RoutingContext
    tiers: tuple[TierReplay, ...]

    @model_validator(mode="after")
    def match_protocol(self) -> Self:
        """Reject partial/truncated replays and draws from a different label space."""
        labels = set(self.context.vocabulary)
        for spec, tier in zip(self.context.tiers, self.tiers, strict=True):
            if len(tier.samples) != spec.draws:
                msg = "Recorded draw count differs from the frozen tier"
                raise ValueError(msg)
            if tier.prediction not in labels or not labels.issuperset(tier.samples):
                msg = "Prediction or sample outside the frozen vocabulary"
                raise ValueError(msg)
        return self


class CalibrationObservation(BoundaryModel):
    """Keep gold labels and paraphrase family IDs on the fitting/evaluation side only."""

    family: Name
    truth: Name
    replay: ReplayInput

    @model_validator(mode="after")
    def check_truth(self) -> Self:
        """Require an explicit oracle label including for no-workflow cases."""
        if self.truth not in self.replay.context.vocabulary:
            msg = "Gold label outside the frozen vocabulary"
            raise ValueError(msg)
        return self


class _FittedTable(BoundaryModel):
    context: RoutingContext
    expires_at: AwareDatetime
    families: Families

    @model_validator(mode="after")
    def check_families(self) -> Self:
        """Record the unique base families used to fit this table."""
        if len(self.families) != len(set(self.families)):
            msg = "Fitting family identifiers must be unique"
            raise ValueError(msg)
        return self


class IsotonicTable(_FittedTable):
    """Map inclusive upper score endpoints to nondecreasing fitted error rates."""

    kind: Literal["isotonic"] = "isotonic"
    mode: ScoreMode
    endpoints: tuple[Probability, ...] = Field(min_length=1)
    rates: tuple[Probability, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def check_segments(self) -> Self:
        """Ensure binary search addresses one valid probability for every segment."""
        if (
            len(self.rates) != len(self.endpoints)
            or tuple(sorted(set(self.endpoints))) != self.endpoints
            or tuple(sorted(self.rates)) != self.rates
        ):
            msg = "Expected ordered unique endpoints with one monotone rate per endpoint"
            raise ValueError(msg)
        return self


class EscalationPolicy(BoundaryModel):
    """Use the held-out operating point after fitting the first-tier error curve."""

    kind: Literal["escalation"] = "escalation"
    table: IsotonicTable
    families: Families
    max_accepted_error: Probability | None

    @model_validator(mode="after")
    def check_tuning(self) -> Self:
        """Keep fit and threshold selection independent and bind a paired model pool."""
        if len(self.table.context.tiers) != PAIRED_TIERS or set(self.families).intersection(
            self.table.families
        ):
            msg = "Threshold selection needs two tiers and held-out families"
            raise ValueError(msg)
        if len(set(self.families)) != len(self.families):
            msg = "Tuning family identifiers must be unique"
            raise ValueError(msg)
        return self


def conformal_rank(n: int, alpha: Decimal) -> int:
    """Compute the exact one-based split-conformal rank from a decimal error budget."""
    if n < 0 or not alpha.is_finite() or not 0 < alpha < 1:
        msg = "Conformal calibration requires n >= 0 and 0 < alpha < 1"
        raise ValueError(msg)
    return ceil((n + 1) * (1 - Fraction(alpha)))


class TierThreshold(BoundaryModel):
    """Use null as the wire representation of a positive infinite cutoff."""

    n: int = Field(gt=0, strict=True)
    rank: int = Field(gt=0, strict=True)
    alpha: Decimal = Field(gt=0, lt=1, allow_inf_nan=False)
    cutoff: Probability | None

    @model_validator(mode="after")
    def check_rank(self) -> Self:
        """Forbid a finite cutoff or a clipped rank on an undersized calibration set."""
        if self.rank != conformal_rank(self.n, self.alpha) or (self.rank > self.n) != (
            self.cutoff is None
        ):
            msg = "Threshold rank or infinite cutoff disagrees with n and alpha"
            raise ValueError(msg)
        return self


class ConformalTable(_FittedTable):
    """Record marginal thresholds fitted on all independent cases at every tier."""

    kind: Literal["conformal"] = "conformal"
    thresholds: tuple[TierThreshold, ...] = Field(min_length=1)

    @property
    def joint_error_bound(self) -> Decimal:
        """Sum the tier budgets without rounding down a claimed upper bound."""
        values = [item.alpha for item in self.thresholds]
        # The validated sum is below one, so the finest fractional scale is sufficient.
        scale = max(len(v.as_tuple().digits) - v.adjusted() - 1 for v in values)
        arithmetic = Context(prec=max(1, scale), Emin=MIN_EMIN, Emax=MAX_EMAX)
        total = Decimal(0)
        for value in values:
            total = arithmetic.add(total, value)
        return total

    @model_validator(mode="after")
    def check_budget(self) -> Self:
        """Bind one threshold per tier to the same unconditional calibration population."""
        if len(self.context.tiers) != len(self.thresholds) or any(
            item.n != len(self.families) for item in self.thresholds
        ):
            msg = "Each tier requires a threshold fitted on every calibration family"
            raise ValueError(msg)
        if sum(Fraction(item.alpha) for item in self.thresholds) >= 1:
            msg = "Total conformal error budget must be less than one"
            raise ValueError(msg)
        return self


class CascadeDecision(BoundaryModel):
    """Keep a clarification distinct from an accepted workflow suggestion."""

    label: Name
    accepted: bool
    reached: int = Field(ge=1)
    cost: Cost
    reason: Name
    prediction_sets: tuple[tuple[str, ...], ...] = ()

    @model_validator(mode="after")
    def check_acceptance(self) -> Self:
        """Every abstention is NONE and every accepted label suggests a workflow."""
        if self.accepted == (self.label == NONE):
            msg = "Only a workflow label can be accepted"
            raise ValueError(msg)
        return self


class EvaluationReport(BoundaryModel):
    """Expose metric denominators, held-out routing outcomes and settled per-request costs."""

    samples: int = Field(gt=0)
    accepted: int = Field(ge=0)
    accepted_errors: int = Field(ge=0)
    accepted_coverage: Probability
    abstention_rate: Probability
    selective_error: Probability | None
    joint_accepted_error_rate: Probability
    calibration_count: int = Field(ge=0)
    brier_score: Probability | None
    ece: Probability | None
    bin_edges: tuple[Probability, ...]
    bin_counts: tuple[int, ...]
    expected_cost: Cost
    always_strong_cost: Cost
    always_strong_basis: Literal["recorded_point", "recorded_batch"]
    joint_error_bound: Decimal | None = Field(ge=0, lt=1)
    tier_calls: tuple[int, ...]
    strong_accepted_coverage: Probability
    strong_selective_error: Probability | None
    mean_tokens: NonnegativeFloat | None = None
    p95_latency_ms: NonnegativeFloat | None = None


type CalibrationArtifact = IsotonicTable | EscalationPolicy | ConformalTable


class ArtifactEnvelope(BoundaryModel):
    """Version a portable YAML 1.2 JSON-profile artifact and its SHA-256 checksum."""

    version: int = Field(ge=1, le=1, strict=True)
    payload: Annotated[
        IsotonicTable | EscalationPolicy | ConformalTable, Field(discriminator="kind")
    ]
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
