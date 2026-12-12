# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Capture tiled proposal decisions once and verify them before offline policy comparisons."""

from pydantic import ValidationError as ModelError

from datakeel.core.errors import ValidationError
from datakeel.core.prelabel_models import CloudModelConfig
from datakeel.core.prelabel_replay_models import (
    MAX_POOL_CANDIDATES,
    CandidateChange,
    CandidatePoolEvidence,
    CandidateReplay,
)
from datakeel.core.prelabel_tiling_models import (
    CandidateSelectionResult,
    RawCandidate,
    SelectionPolicy,
    TileWindow,
)
from datakeel.prelabel.parse import ParsedReply
from datakeel.prelabel.tiling import (
    merge_with_candidates,
    plan_tiles,
    resolve_cloud_replies,
    select_candidates,
    touches_internal_edge,
    touches_outer_edge,
)


def _check_box(candidate: RawCandidate, tile: TileWindow, margin: float) -> None:
    x1, y1, x2, y2 = candidate.box
    if not (
        tile.x <= x1 < x2 <= tile.x + tile.width
        and tile.y <= y1 < y2 <= tile.y + tile.height
        and x2 - x1 >= 1
        and y2 - y1 >= 1
    ):
        msg = "Candidate pool contains a box outside the source tile or below one pixel"
        raise ValidationError(msg)
    if (
        candidate.scale != tile.scale
        or candidate.mirrored_iou is not None
        or candidate.touches_internal_edge != touches_internal_edge(candidate.box, tile, margin)
        or candidate.touches_outer_edge != touches_outer_edge(candidate.box, tile, margin)
    ):
        msg = "Candidate pool primary-view metadata does not match the source tile"
        raise ValidationError(msg)


def _check_geometry(evidence: CandidatePoolEvidence) -> None:
    first = evidence.tiles[0]
    if evidence.tiles != plan_tiles(first.full_width, first.full_height, evidence.config):
        msg = "Candidate pool differs from the complete primary tile plan"
        raise ValidationError(msg)
    positions = {tile.tile_id: index for index, tile in enumerate(evidence.tiles)}
    previous = 0
    for index, item in enumerate(evidence.candidates, start=1):
        position = positions.get(item.tile_id, -1)
        if position < previous or item.candidate_id != f"cand-{index:05d}":
            msg = "Candidate pool references unknown or out-of-order tile observations"
            raise ValidationError(msg)
        _check_box(item, evidence.tiles[position], evidence.config.exclude_internal_edge_margin)
        previous = position


def resolve_cloud_replies_with_evidence(
    config: CloudModelConfig,
    tiles: tuple[TileWindow, ...],
    parsed: list[ParsedReply | None],
) -> tuple[ParsedReply | None, ParsedReply | None, CandidatePoolEvidence | None]:
    """Return normal predictions plus all primary proposals for a complete bounded tiled merge.

    Plain predictions and failed merges have no pool. If a successful tiled merge exceeds the
    per-image limit, preserve its prediction but never offer partial evidence as replayable.
    """
    if config.tiling is None:
        primary, mirrored = resolve_cloud_replies(config, tiles, parsed)
        return primary, mirrored, None
    primary, selection, candidates = merge_with_candidates(tiles, parsed, config.tiling)
    mirrored = parsed[len(tiles)] if len(parsed) > len(tiles) else None
    if primary is None or len(candidates) > MAX_POOL_CANDIDATES:
        return primary, mirrored, None
    evidence = CandidatePoolEvidence.capture(config.tiling, tiles, candidates, selection)
    _check_geometry(evidence)
    return primary, mirrored, evidence


def _changes(
    kept_in: CandidateSelectionResult, dropped_in: CandidateSelectionResult
) -> tuple[CandidateChange, ...]:
    suppressed = {item.candidate_id: item for item in dropped_in.suppressed}
    return tuple(
        CandidateChange(candidate=item, suppression=suppressed[item.candidate_id])
        for item in kept_in.kept
        if item.candidate_id in suppressed
    )


def replay_candidate_pool(
    evidence: CandidatePoolEvidence, policy: SelectionPolicy
) -> CandidateReplay:
    """Reproduce every recorded decision before comparing a policy on that same pool.

    This compares box selection only. The edge margin belongs to the original observations,
    and a restored proposal is not a verified detection. No provider, image or store is used.
    """
    try:
        # Frozen instances may still come from unchecked model_copy or model_construct calls.
        pool = CandidatePoolEvidence.model_validate(evidence.model_dump(), strict=True)
        target = SelectionPolicy.model_validate(policy.model_dump(), strict=True)
    except ModelError as exc:
        msg = "Invalid candidate pool or selection policy"
        raise ValidationError(msg) from exc
    _check_geometry(pool)
    before = select_candidates(pool.candidates, pool.policy)
    if (
        tuple(item.candidate_id for item in before.kept) != pool.kept_ids
        or before.suppressed != pool.suppressed
        or before.counts != pool.counts
    ):
        msg = "Candidate pool selection cannot reproduce the recorded decisions"
        raise ValidationError(msg)
    after = before if target == pool.policy else select_candidates(pool.candidates, target)
    return CandidateReplay(
        source_digest=pool.digest,
        original_policy=pool.policy,
        policy=target,
        before=before,
        after=after,
        restored=_changes(after, before),
        removed=_changes(before, after),
    )
