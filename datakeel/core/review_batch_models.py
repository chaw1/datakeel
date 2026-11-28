# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Frozen observations, bounded review batches and directional caption audit contracts."""

from typing import Annotated, Literal, Self

from pydantic import ConfigDict, Field, computed_field, field_validator, model_validator

from datakeel.core.models import BoundaryModel

AssetId = Annotated[str, Field(strict=True, pattern=r"\S")]
type EdgeKind = Literal["exact", "dhash", "text", "caption"]
type CaptionStatus = Literal["redundant", "complementary", "mismatch", "unresolved"]
type VerdictSource = Literal["human", "replay"]
type CaptionBasis = (
    VerdictSource | Literal["identical_pixels_and_caption", "empty_caption", "no_witness"]
)


class SimilarityEdge(BoundaryModel):
    """Record one direct observation with a normalized, higher-is-closer score."""

    source_id: AssetId
    target_id: AssetId
    kind: EdgeKind
    score: float = Field(ge=0, le=1, allow_inf_nan=False, strict=True)

    @field_validator("score")
    @classmethod
    def canonical_zero(cls, score: float) -> float:
        """Give positive and negative zero the same serialized score for deterministic ties."""
        return 0.0 if score == 0 else score

    @model_validator(mode="after")
    def distinct_endpoints(self) -> Self:
        """Require observations between distinct asset records."""
        if self.source_id == self.target_id:
            msg = "Similarity edges must connect two distinct assets"
            raise ValueError(msg)
        return self


class ReviewBatch(BoundaryModel):
    """Group asset IDs for pair review and retain only directly observed edges."""

    asset_ids: tuple[AssetId, ...] = Field(min_length=1)
    observed_edges: tuple[SimilarityEdge, ...]

    @model_validator(mode="after")
    def check_members(self) -> Self:
        """Require unique members and a batch-local source for every observation."""
        members = set(self.asset_ids)
        if len(members) != len(self.asset_ids):
            msg = "Review batch members must be unique"
            raise ValueError(msg)
        if any(
            e.source_id not in members or e.target_id not in members for e in self.observed_edges
        ):
            msg = "Both observed endpoints must be members of the batch"
            raise ValueError(msg)
        return self

    @computed_field
    @property
    def pair_count(self) -> int:
        """Count all unordered pairs a reviewer could inspect within this batch."""
        n = len(self.asset_ids)
        return n * (n - 1) // 2


class SkippedBridgeEdge(BoundaryModel):
    """Preserve an over-cap observation with both component sizes at decision time."""

    edge: SimilarityEdge
    source_size: int = Field(gt=0, strict=True)
    target_size: int = Field(gt=0, strict=True)


class ReviewBatchProjection(BoundaryModel):
    """Return a bounded partition and the observations crossing its boundaries."""

    max_cluster_size: int = Field(gt=0, strict=True)
    batches: tuple[ReviewBatch, ...]
    skipped_bridges: tuple[SkippedBridgeEdge, ...]

    @model_validator(mode="after")
    def check_partition(self) -> Self:
        """Check the cap, unique membership and the recorded reason for every cut."""
        membership: dict[str, int] = {}
        for index, batch in enumerate(self.batches):
            if len(batch.asset_ids) > self.max_cluster_size or any(
                member in membership for member in batch.asset_ids
            ):
                msg = "Review batches must be disjoint and fit the cap"
                raise ValueError(msg)
            membership.update(dict.fromkeys(batch.asset_ids, index))
        for bridge in self.skipped_bridges:
            left = membership.get(bridge.edge.source_id)
            right = membership.get(bridge.edge.target_id)
            if (
                left is None
                or right is None
                or left == right
                or bridge.source_size + bridge.target_size <= self.max_cluster_size
                or bridge.source_size > len(self.batches[left].asset_ids)
                or bridge.target_size > len(self.batches[right].asset_ids)
            ):
                msg = "Skipped edge must cross two batches with sizes explaining the rejected union"
                raise ValueError(msg)
        return self

    @computed_field
    @property
    def review_pair_count(self) -> int:
        """Sum possible within-batch comparisons, including unobserved pairs."""
        return sum(batch.pair_count for batch in self.batches)


class ReviewBatchComparison(BoundaryModel):
    """Contrast curation batches with uncapped connectivity on the supplied graph."""

    projection: ReviewBatchProjection
    complete_exclusion_components: tuple[tuple[AssetId, ...], ...]


class _CaptionInput(BoundaryModel):
    # model_copy(update=...) can change snapshots or verdicts without validating the update.
    model_config = ConfigDict(revalidate_instances="always")


class CaptionRecord(_CaptionInput):
    """Freeze a versioned asset ID, its original caption and optional exact pixel digest."""

    asset_id: AssetId
    caption: str = Field(strict=True)
    pixel_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$", strict=True)


class CaptionVerdict(_CaptionInput):
    """Adjudicate whether the kept record covers the removed caption on the same visual subject."""

    removed: CaptionRecord
    retained: CaptionRecord
    status: CaptionStatus
    source: VerdictSource

    @model_validator(mode="after")
    def possible_coverage(self) -> Self:
        """Require retained text for an assertion that covers a nonempty caption."""
        if (
            self.status == "redundant"
            and self.removed.caption.strip()
            and not self.retained.caption.strip()
        ):
            msg = "An empty retained caption cannot cover nonempty removed text"
            raise ValueError(msg)
        return self


class RetainedCaptionRequest(_CaptionInput):
    """Bind a proposed partition and any directional judgments to the same record snapshots."""

    removed: tuple[CaptionRecord, ...]
    retained: tuple[CaptionRecord, ...]
    verdicts: tuple[CaptionVerdict, ...] = ()

    @model_validator(mode="after")
    def bind_verdicts(self) -> Self:
        """Reject ambiguous asset membership, stale witnesses and conflicting judgments."""
        removed = {r.asset_id: r for r in self.removed}
        retained = {r.asset_id: r for r in self.retained}
        if len(removed.keys() | retained.keys()) != len(self.removed) + len(self.retained):
            msg = "Each asset ID must occur exactly once in the proposal"
            raise ValueError(msg)
        seen: set[tuple[str, str]] = set()
        for verdict in self.verdicts:
            left, right = verdict.removed.asset_id, verdict.retained.asset_id
            if removed.get(left) != verdict.removed or retained.get(right) != verdict.retained:
                msg = "Verdict snapshots must match current removed and retained records"
                raise ValueError(msg)
            if (left, right) in seen:
                msg = "Only one verdict is allowed per directed pair"
                raise ValueError(msg)
            seen.add((left, right))
        return self


class CaptionFinding(BoundaryModel):
    """Explain one proposed removal with its original caption and any retained witness."""

    removed: CaptionRecord
    status: CaptionStatus
    retained_id: AssetId | None
    basis: CaptionBasis


class RetainedCaptionReport(BoundaryModel):
    """List the findings for every proposed removal and identify records to preserve."""

    findings: tuple[CaptionFinding, ...]

    @computed_field
    @property
    def recommend_keep_ids(self) -> tuple[str, ...]:
        """Keep every record whose caption lacks a demonstrated surviving equivalent."""
        return tuple(f.removed.asset_id for f in self.findings if f.status != "redundant")
