# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Versioned, bounded primary-view evidence and counterfactual box decisions."""

from typing import Annotated, Literal, Self

from pydantic import Field, JsonValue, model_validator

from datakeel.core.models import BoundaryModel
from datakeel.core.prelabel_tiling_models import (
    CandidateSelectionResult,
    RawCandidate,
    SelectionGateCounts,
    SelectionPolicy,
    SuppressedCandidate,
    TileWindow,
    TilingConfig,
)
from datakeel.core.vector_models import Digest, vector_hash

# Bound persisted geometry and the cost of replaying quadratic suppression. Never truncate a pool.
MAX_POOL_CANDIDATES = 2048
_CandidateId = Annotated[str, Field(pattern=r"^cand-[0-9]{5}$")]


def _canonical_zeros(value: JsonValue) -> JsonValue:
    """Match browser exports where JSON.stringify turns numeric -0 into 0."""
    if isinstance(value, dict):
        return {key: _canonical_zeros(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_canonical_zeros(item) for item in value]
    return 0.0 if isinstance(value, float) and value == 0.0 else value


class _PoolContents(BoundaryModel):
    schema_version: Literal["1.0"]
    config: TilingConfig
    tiles: tuple[TileWindow, ...] = Field(min_length=1, max_length=256)
    candidates: tuple[RawCandidate, ...] = Field(max_length=MAX_POOL_CANDIDATES)
    policy: SelectionPolicy
    kept_ids: tuple[_CandidateId, ...] = Field(max_length=MAX_POOL_CANDIDATES)
    suppressed: tuple[SuppressedCandidate, ...] = Field(max_length=MAX_POOL_CANDIDATES)
    counts: SelectionGateCounts

    def fingerprint(self) -> str:
        """Hash canonical values, including their order and the selection algorithm version."""
        return vector_hash(_canonical_zeros(self.model_dump(mode="json", exclude={"digest"})))


class CandidatePoolEvidence(_PoolContents):
    """Complete primary candidate pool for one successful tiled prediction.

    The checksum detects drift. Source identity and authorization belong to the enclosing
    revision. Mirrored checks, classification, parse errors and raw provider data are excluded.
    """

    digest: Digest

    @classmethod
    def capture(
        cls,
        config: TilingConfig,
        tiles: tuple[TileWindow, ...],
        candidates: tuple[RawCandidate, ...],
        selection: CandidateSelectionResult,
    ) -> Self:
        """Seal the actual selection result without a second pass over the candidate pairs."""
        contents = _PoolContents(
            schema_version="1.0",
            config=config,
            tiles=tiles,
            candidates=candidates,
            policy=SelectionPolicy.from_tiling(config),
            kept_ids=tuple(item.candidate_id for item in selection.kept),
            suppressed=selection.suppressed,
            counts=selection.counts,
        )
        return cls(**dict(contents), digest=contents.fingerprint())

    @model_validator(mode="after")
    def check_contents(self) -> Self:
        """Require one decision per candidate and no references outside this pool."""
        if self.policy != SelectionPolicy.from_tiling(self.config):
            msg = "Candidate pool policy differs from the recorded tiling config"
            raise ValueError(msg)
        if self.counts.raw_total != len(self.candidates) or self.counts.kept != len(self.kept_ids):
            msg = "Candidate pool counts differ from the recorded selection"
            raise ValueError(msg)
        ids = {item.candidate_id for item in self.candidates}
        kept = set(self.kept_ids)
        decisions = (*self.kept_ids, *(item.candidate_id for item in self.suppressed))
        if len(decisions) != len(ids) or len(ids) != len(self.candidates) or ids != set(decisions):
            msg = "Candidate pool IDs must be unique and fully partitioned"
            raise ValueError(msg)
        if any(
            item.retained_id is not None and item.retained_id not in kept
            for item in self.suppressed
        ):
            msg = "Candidate pool references an unknown retained box"
            raise ValueError(msg)
        if self.digest != self.fingerprint():
            msg = "Candidate pool checksum mismatch"
            raise ValueError(msg)
        return self


class CandidateChange(BoundaryModel):
    """Pair a flipped decision with its geometry and the gate responsible for suppression."""

    candidate: RawCandidate
    suppression: SuppressedCandidate


class CandidateReplay(BoundaryModel):
    """Compare two selections over identical, verified primary boxes, without new inference."""

    source_digest: Digest
    original_policy: SelectionPolicy
    policy: SelectionPolicy
    before: CandidateSelectionResult
    after: CandidateSelectionResult
    restored: tuple[CandidateChange, ...]
    removed: tuple[CandidateChange, ...]
