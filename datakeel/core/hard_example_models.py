# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Immutable, disjoint inputs for local region selection and subsequent human review."""

import unicodedata
from typing import Annotated, Literal, Self, cast

from pydantic import AfterValidator, BeforeValidator, ConfigDict, Field, model_validator

from datakeel.core.hard_example_origins import validate_region_origins
from datakeel.core.models import BoundaryModel
from datakeel.core.training_models import SplitName
from datakeel.core.vector_models import Digest, vector_hash
from datakeel.core.vector_results import VectorSample

MAX_REGIONS = 5_000
MAX_BUDGET = 200
MAX_SEEDS = 32
MAX_COORDINATES = 4_194_304
type HardExampleStrategy = Literal["random", "risk", "similarity", "diverse"]
type ExclusionReason = Literal["seed", "held_out", "seed_group", "held_out_group"]
STRATEGIES: tuple[HardExampleStrategy, ...] = ("random", "risk", "similarity", "diverse")


def _normalized(value: str) -> str:
    if not value.isprintable() or not unicodedata.is_normalized("NFC", value):
        msg = "hard_example_noncanonical_id"
        raise ValueError(msg)
    return value


_ID = Annotated[
    str,
    Field(strict=True, min_length=1, max_length=200, pattern=r"^\S+$"),
    AfterValidator(_normalized),
]
_Unit = Annotated[float, Field(strict=True, ge=0, le=1, allow_inf_nan=False)]
_Cosine = Annotated[float, Field(strict=True, ge=-1, le=1, allow_inf_nan=False)]
_Scalar = Annotated[float, Field(strict=True, allow_inf_nan=False)]
_Count = Annotated[int, Field(strict=True, ge=0)]
_Budget = Annotated[int, Field(strict=True, ge=1, le=MAX_BUDGET)]
_Seed = Annotated[int, Field(strict=True, ge=0, lt=2**32)]


def _ordered_coordinates(value: object) -> object:
    if isinstance(value, (list, tuple)):
        return tuple(cast("list[object] | tuple[object, ...]", value))
    msg = "hard_example_unordered_coordinates"
    raise ValueError(msg)


def _canonical_vector(value: tuple[float, ...]) -> tuple[float, ...]:
    rounded = VectorSample.round_f32(value)
    if not any(rounded):
        msg = "hard_example_zero_vector"
        raise ValueError(msg)
    return rounded


class _Input(BoundaryModel):
    # Copies with updates may bypass validation, including nested rows and review verdicts.
    model_config = ConfigDict(revalidate_instances="always")


_Edge = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]
_CandidateId = Annotated[str, Field(pattern=r"^cand-[0-9]{5}$")]
type RegionBox = tuple[_Edge, _Edge, _Edge, _Edge]


class RegionOrigin(_Input):
    """Retain native display coordinates and the evidence behind a particular proposal."""

    task_id: _ID
    box: RegionBox
    revision_id: _ID | None = None
    candidate_id: _CandidateId | None = None
    pool_digest: Digest | None = None

    @model_validator(mode="after")
    def check_origin(self) -> Self:
        """Manual boxes do not have model evidence. Persist complete links for all others."""
        x1, y1, x2, y2 = self.box
        fields = (self.revision_id, self.candidate_id, self.pool_digest)
        if x1 >= x2 or y1 >= y2 or (any(fields) and not all(fields)):
            message = "invalid_region_origin"
            raise ValueError(message)
        return self


class PlannedRegion(_Input):
    """Choose either a manual region or one raw proposal, including suppressed boxes."""

    region_id: _ID
    risk_score: _Unit
    box: RegionBox | None = None
    candidate_id: _CandidateId | None = None

    @model_validator(mode="after")
    def one_source(self) -> Self:
        """Do not allow callers to silently override a recorded proposal."""
        if (self.box is None) == (self.candidate_id is None):
            message = "region_requires_box_or_candidate"
            raise ValueError(message)
        return self


class RegionSource(_Input):
    """Describe one authorized task and its known split and grouping information."""

    task_id: _ID
    revision_id: _ID | None = None
    split: SplitName
    source_group: _ID
    duplicate_group: _ID
    regions: tuple[PlannedRegion, ...] = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def pin_revision(self) -> Self:
        """A candidate identifier only makes sense within one recorded revision."""
        if any(region.candidate_id for region in self.regions) != bool(self.revision_id):
            message = "region_revision_mismatch"
            raise ValueError(message)
        return self


class RegionPlan(_Input):
    """Prepare a small trial from the original task images and explicit seed regions."""

    schema_version: Literal["1"]
    project_id: _ID
    confirmed_seed_ids: tuple[_ID, ...] = Field(min_length=1, max_length=MAX_SEEDS)
    budget: _Budget
    random_seed: _Seed = 0
    diversity_weight: _Unit = 0.4
    align_edges: bool = Field(default=False, strict=True)
    sources: tuple[RegionSource, ...] = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def validate_plan(self) -> Self:
        """Reject contradictory plans before touching any stored images."""
        ids = [region.region_id for item in self.sources for region in item.regions]
        seeds = set(self.confirmed_seed_ids)
        if (
            len({item.task_id for item in self.sources}) != len(self.sources)
            or len(ids) > MAX_REGIONS
            or len(set(ids)) != len(ids)
            or len(seeds) != len(self.confirmed_seed_ids)
            or not seeds.issubset(ids)
        ):
            message = "invalid_region_plan"
            raise ValueError(message)
        return self


class HardExampleRow(_Input):
    """Bind a local crop to its frozen source, leakage identities and encoder configuration."""

    region_id: _ID
    sample_id: _ID
    content_revision: Digest
    source_group: _ID
    duplicate_group: _ID
    split: SplitName
    encoder_digest: Digest
    origin: RegionOrigin | None = Field(default=None, exclude_if=lambda value: value is None)
    vector: Annotated[
        tuple[_Scalar, ...],
        Field(min_length=1, max_length=2048),
        BeforeValidator(_ordered_coordinates),
        AfterValidator(_canonical_vector),
    ]
    risk_score: _Unit


class HardExampleRequest(_Input):
    """Select from one version and encoding space without access to review outcomes."""

    schema_version: Literal["1"]
    dataset_id: _ID
    version_id: _ID
    encoder_digest: Digest
    confirmed_seed_ids: tuple[_ID, ...] = Field(min_length=1, max_length=MAX_SEEDS)
    budget: _Budget
    random_seed: _Seed = 0
    diversity_weight: _Unit = 0.4
    rows: tuple[HardExampleRow, ...] = Field(min_length=1, max_length=MAX_REGIONS)

    @model_validator(mode="after")
    def validate_pool(self) -> Self:
        """Require unique regions, coherent sample identities and a bounded shared space."""
        by_id = {row.region_id: row for row in self.rows}
        if len(by_id) != len(self.rows):
            msg = "hard_example_duplicate_region"
            raise ValueError(msg)
        seeds = set(self.confirmed_seed_ids)
        if len(seeds) != len(self.confirmed_seed_ids) or not seeds.issubset(by_id):
            msg = "hard_example_invalid_seeds"
            raise ValueError(msg)
        width = len(self.rows[0].vector)
        if width * len(self.rows) > MAX_COORDINATES:
            msg = "hard_example_coordinate_limit"
            raise ValueError(msg)
        samples: dict[str, tuple[str, str]] = {}
        for row in self.rows:
            if len(row.vector) != width or row.encoder_digest != self.encoder_digest:
                msg = "hard_example_incompatible_embedding"
                raise ValueError(msg)
            identity = (row.content_revision, row.split)
            if samples.setdefault(row.sample_id, identity) != identity:
                msg = "hard_example_ambiguous_sample"
                raise ValueError(msg)
        validate_region_origins(self.rows)
        return self

    def digest(self) -> str:
        """Include every eligible or excluded row, independent of array order."""
        header = self.model_dump(mode="json", exclude={"rows", "confirmed_seed_ids"})
        row_hashes = [vector_hash(row.model_dump(mode="json")) for row in self.rows]
        return vector_hash([header, sorted(self.confirmed_seed_ids), sorted(row_hashes)])


class HardExampleExclusion(BoundaryModel):
    """Explain a removed region without exposing its vector or review data."""

    region_id: _ID
    reason: ExclusionReason


class HardExamplePick(BoundaryModel):
    """Explain a single reviewed unit, its nearest seed and the strategy-specific ranking."""

    region_id: _ID
    sample_id: _ID
    content_revision: Digest
    rank: _Budget
    nearest_seed_id: _ID
    similarity: _Cosine
    risk_score: _Unit
    score: _Cosine
    redundancy: _Unit | None


class HardExampleRanking(BoundaryModel):
    """Freeze one fixed-budget queue in exact review order."""

    strategy: HardExampleStrategy
    picks: tuple[HardExamplePick, ...] = Field(max_length=MAX_BUDGET)


class HardExampleSelection(BoundaryModel):
    """Pin the complete experiment configuration and all selected identities."""

    schema_version: Literal["1"] = "1"
    dataset_id: _ID
    version_id: _ID
    encoder_digest: Digest
    request_digest: Digest
    confirmed_seed_ids: tuple[_ID, ...] = Field(min_length=1, max_length=MAX_SEEDS)
    budget: _Budget
    random_seed: _Seed
    diversity_weight: _Unit
    eligible_regions: _Count
    eligible_groups: _Count
    shortfall: _Count
    exclusions: tuple[HardExampleExclusion, ...] = Field(max_length=MAX_REGIONS)
    strategies: tuple[HardExampleRanking, ...] = Field(max_length=len(STRATEGIES))

    def _check_references(self) -> None:
        seeds = set(self.confirmed_seed_ids)
        removed = {row.region_id for row in self.exclusions if row.reason == "seed"}
        if (
            len(seeds) != len(self.confirmed_seed_ids)
            or seeds != removed
            or len(self.exclusions) != len({item.region_id for item in self.exclusions})
            or self.eligible_regions + len(self.exclusions) > MAX_REGIONS
        ):
            msg = "hard_example_invalid_exclusions"
            raise ValueError(msg)
        seen: dict[str, tuple[str, str, str, float, float]] = {}
        for ranking in self.strategies:
            for pick in ranking.picks:
                identity = (
                    pick.sample_id,
                    pick.content_revision,
                    pick.nearest_seed_id,
                    pick.similarity,
                    pick.risk_score,
                )
                if (
                    pick.nearest_seed_id not in seeds
                    or seen.setdefault(pick.region_id, identity) != identity
                ):
                    msg = "hard_example_inconsistent_region"
                    raise ValueError(msg)
        if len(seen) > self.eligible_regions:
            msg = "hard_example_invalid_counts"
            raise ValueError(msg)

    @model_validator(mode="after")
    def check_rankings(self) -> Self:
        """Prevent selective omission, unequal counts or repeated images within a queue."""
        if tuple(row.strategy for row in self.strategies) != STRATEGIES:
            msg = "hard_example_incomplete_strategies"
            raise ValueError(msg)
        expected = min(self.eligible_groups, self.budget)
        if self.eligible_regions < self.eligible_groups or self.shortfall != self.budget - expected:
            msg = "hard_example_invalid_counts"
            raise ValueError(msg)
        blocked = set(self.confirmed_seed_ids) | {item.region_id for item in self.exclusions}
        for ranking in self.strategies:
            ids = {pick.region_id for pick in ranking.picks}
            if (
                ids & blocked
                or len(ids) != expected
                or len({pick.sample_id for pick in ranking.picks}) != expected
                or tuple(pick.rank for pick in ranking.picks) != tuple(range(1, expected + 1))
            ):
                msg = "hard_example_invalid_picks"
                raise ValueError(msg)
        self._check_references()
        return self


class HardExampleReport(HardExampleSelection):
    """Attach a replay checksum to a selection before accepting any reviews."""

    selection_digest: Digest

    @classmethod
    def seal(cls, selection: HardExampleSelection) -> Self:
        """Hash the complete public selection without storing the region vectors."""
        data = selection.model_dump(mode="json")
        return cls.model_validate({**data, "selection_digest": vector_hash(data)})

    @model_validator(mode="after")
    def check_digest(self) -> Self:
        """Reject edited queues, including changes to branch order, scores and exclusions."""
        payload = self.model_dump(mode="json", exclude={"selection_digest"})
        if vector_hash(payload) != self.selection_digest:
            msg = "hard_example_selection_modified"
            raise ValueError(msg)
        return self


class HardExampleReview(_Input):
    """Require an explicit verdict. Repeated error IDs describe one underlying error."""

    region_id: _ID
    content_revision: Digest
    error_id: _ID | None
    review_ms: int = Field(strict=True, gt=0, le=86_400_000)
    cost_nanos: int = Field(strict=True, ge=0, le=10**13)


class HardExampleReviews(_Input):
    """Collect the human verdicts for exactly the union of all frozen queues."""

    schema_version: Literal["1"]
    selection_digest: Digest
    rows: tuple[HardExampleReview, ...] = Field(max_length=MAX_BUDGET * len(STRATEGIES))

    @model_validator(mode="after")
    def unique_reviews(self) -> Self:
        """Disallow contradictory or repeated observations for one region."""
        if len({row.region_id for row in self.rows}) != len(self.rows):
            msg = "hard_example_duplicate_review"
            raise ValueError(msg)
        return self


class HardExampleMetrics(BoundaryModel):
    """Measure the cost and confirmed yield of one recommendation queue."""

    strategy: HardExampleStrategy
    reviewed: _Count
    confirmed_errors: _Count
    independent_errors: _Count
    review_ms: _Count
    cost_nanos: _Count
    errors_per_hour: _Scalar | None
    cost_per_error_nanos: _Scalar | None


class HardExampleEvaluation(BoundaryModel):
    """Evaluate review yield only, without attributing downstream model improvements."""

    schema_version: Literal["1"] = "1"
    currency: Literal["CNY"] = "CNY"
    selection_digest: Digest
    reviews_digest: Digest
    strategies: tuple[HardExampleMetrics, ...]
