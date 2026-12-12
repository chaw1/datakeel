# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Regress primary-view capture, offline policy deltas and evidence integrity."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from PIL import Image
from pydantic import ValidationError as ModelError

from datakeel.core.errors import ValidationError
from datakeel.core.prelabel_models import CloudModelConfig
from datakeel.core.prelabel_replay_models import MAX_POOL_CANDIDATES, CandidatePoolEvidence
from datakeel.core.prelabel_tiling_models import SelectionPolicy, TilingConfig
from datakeel.prelabel import (
    ParsedReply,
    encode_tile_view,
    merge_tiled_replies,
    parse_reply,
    plan_tiles,
    replay_candidate_pool,
    resolve_cloud_replies,
    resolve_cloud_replies_with_evidence,
)
from datakeel.prelabel.parse import Detection

if TYPE_CHECKING:
    from datakeel.core.prelabel_tiling_models import TileWindow

_EMPTY = ParsedReply((), None, None, ())
_CONFIG = TilingConfig(min_confidence=0.4, min_box_area=10.0)
_ORIGINAL = Detection("ear", (390, 100, 430, 140), 0.99)


def _cloud(tiling: TilingConfig | None) -> CloudModelConfig:
    return CloudModelConfig(
        model="model-not-in-evidence",
        base_url="https://example.com",
        credential_env="FIXTURE_SOURCE",
        input_price=0.001,
        output_price=0.002,
        request_parameters={"other": "provider-settings"},
        tiling=tiling,
    )


def _replies() -> list[ParsedReply | None]:
    whole = ParsedReply((_ORIGINAL,), ("classification",), 0.85, (("malformed", "raw-fragment"),))
    left = ParsedReply(
        (
            Detection("ear", _ORIGINAL.box, 0.65),
            Detection("ear", (480, 200, 511, 240), 0.92),
            Detection("ear", (90, 100, 130, 140), 0.2),
            Detection("ear", (390, 100, 430, 184), 0.55),
        ),
        None,
        None,
        (),
    )
    right = ParsedReply(
        (
            Detection("kernel", (395, 105, 425, 135), 0.98),
            Detection("ear", (850, 80, 880, 125), None),
            Detection("ear", (740, 90, 742, 92), 0.96),
        ),
        None,
        None,
        (),
    )
    mirror = ParsedReply((Detection("mirror-only", _ORIGINAL.box, 0.92),), None, None, ())
    return [whole, left, right, mirror]


def _pool() -> CandidatePoolEvidence:
    tiles = plan_tiles(880, 512, _CONFIG)
    _, _, pool = resolve_cloud_replies_with_evidence(_cloud(_CONFIG), tiles, _replies())
    assert pool is not None
    return pool


def _reseal(pool: CandidatePoolEvidence, **updates: object) -> CandidatePoolEvidence:
    changed = pool.model_copy(update=updates)
    return changed.model_copy(update={"digest": changed.fingerprint()})


def test_full_capture_preserves_legacy_merge_without_retaining_reply_data() -> None:
    """Obtain each proposal from complete primaries only, including every kind of rejection."""
    config = _cloud(_CONFIG)
    tiles = plan_tiles(880, 512, _CONFIG)
    replies = _replies()
    primary, mirror, pool = resolve_cloud_replies_with_evidence(config, tiles, replies)
    assert (primary, mirror) == resolve_cloud_replies(config, tiles, replies)
    assert mirror == replies[-1]
    assert pool is not None
    merged, selection = merge_tiled_replies(tiles, replies, _CONFIG)
    assert merged == primary
    assert pool.counts == selection.counts
    assert pool.counts.model_dump() == {
        "raw_total": 8,
        "kept": 3,
        "low_confidence": 1,
        "small_area": 1,
        "internal_edge_truncated": 1,
        "nms_duplicate": 1,
        "containment_duplicate": 1,
    }
    assert pool.kept_ids == ("cand-00006", "cand-00002", "cand-00007")
    assert pool.suppressed == selection.suppressed
    assert pool.policy == SelectionPolicy.from_tiling(_CONFIG)
    assert pool.tiles == tiles
    assert [item.candidate_id for item in pool.candidates] == [f"cand-{n:05d}" for n in range(1, 9)]
    assert pool.candidates[2].touches_internal_edge
    assert pool.candidates[6].touches_outer_edge
    raw = pool.model_dump_json()
    for excluded in (
        "mirror-only",
        "raw-fragment",
        "classification",
        "model-not-in-evidence",
        "FIXTURE_SOURCE",
        "example.com",
        "provider-settings",
    ):
        assert excluded not in raw
    assert CandidatePoolEvidence.model_validate_json(raw, strict=True) == pool
    assert CandidatePoolEvidence.model_validate(pool.model_dump(mode="json")) == pool
    assert resolve_cloud_replies_with_evidence(config, tiles, [*replies[:3], None])[2] == pool


def test_original_policy_exactly_reproduces_saved_decisions_without_requerying(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An identical policy reconstructs the same kept order and every suppressed decision."""
    pool = _pool()
    _, original = merge_tiled_replies(pool.tiles, _replies(), _CONFIG)

    def no_network(*args: object, **kwargs: object) -> None:
        pytest.fail("Replaying proposal selection must not call a model")

    monkeypatch.setattr("httpx.Client.send", no_network)
    restored_pool = CandidatePoolEvidence.model_validate_json(pool.model_dump_json())
    result = replay_candidate_pool(restored_pool, pool.policy)
    assert result.before == result.after == original
    assert result.source_digest == pool.digest
    assert result.restored == result.removed == ()
    assert result.original_policy == result.policy == pool.policy


def test_counterfactual_can_both_restore_and_remove_with_exact_causes() -> None:
    """Higher confidence can recover a whole-view box suppressed by a lower-scored tile."""
    pool = _pool()
    original = pool.model_dump_json()
    policy = SelectionPolicy(min_confidence=0.9, exclude_internal_edge=False, min_box_area=4.0)
    replay = replay_candidate_pool(pool, policy)
    assert replay.policy == policy
    assert replay.original_policy == pool.policy
    assert replay.before.counts.kept == 3
    assert replay.after.counts.kept == 5
    assert [
        (change.candidate.candidate_id, change.suppression.reason, change.suppression.retained_id)
        for change in replay.restored
    ] == [
        ("cand-00008", "small_area", None),
        ("cand-00003", "internal_edge_truncated", None),
        ("cand-00001", "nms_duplicate", "cand-00002"),
    ]
    assert replay.restored[1].candidate.box == (480, 200, 511, 240)
    assert replay.restored[2].suppression.detail == "IoU=1.000"
    assert len(replay.removed) == 1
    removed = replay.removed[0]
    assert removed.candidate.candidate_id == "cand-00002"
    assert removed.suppression.reason == "low_confidence"
    assert removed.suppression.detail == "confidence=0.650"
    assert pool.model_dump_json() == original
    assert replay_candidate_pool(pool, policy) == replay


def test_disabling_containment_keeps_cross_class_and_regular_nms_decisions() -> None:
    """A larger nested box is restored with the reference responsible for suppressing it."""
    pool = _pool()
    replay = replay_candidate_pool(
        pool, pool.policy.model_copy(update={"containment_threshold": None})
    )
    assert replay.removed == ()
    assert len(replay.restored) == 1
    change = replay.restored[0]
    assert change.candidate.candidate_id == "cand-00005"
    assert change.suppression.reason == "containment_duplicate"
    assert change.suppression.retained_id == "cand-00002"
    assert replay.after.counts.nms_duplicate == 1
    assert replay.after.counts.containment_duplicate == 0
    assert {item.label for item in replay.after.kept} == {"ear", "kernel"}


def test_failed_or_plain_runs_never_masquerade_as_a_verified_empty_pool() -> None:
    """Empty successful predictions are replayable, missing primaries or plain replies are not."""
    config = _cloud(_CONFIG)
    tiles = plan_tiles(880, 512, _CONFIG)
    resolve = resolve_cloud_replies_with_evidence
    assert resolve(_cloud(None), (), [_EMPTY, _EMPTY]) == (_EMPTY, _EMPTY, None)
    assert resolve(config, tiles, [_EMPTY]) == (None, None, None)
    assert resolve(config, tiles, [_EMPTY, None, _EMPTY, _EMPTY]) == (None, _EMPTY, None)
    primary, mirror, pool = resolve(config, tiles, [_EMPTY] * len(tiles))
    assert primary == _EMPTY
    assert mirror is None
    assert pool is not None
    assert pool.counts.raw_total == 0
    assert replay_candidate_pool(pool, SelectionPolicy()).after.counts.kept == 0


def test_capture_limit_is_inclusive_and_does_not_truncate_a_prediction() -> None:
    """Overflow omits the whole pool and keeps a valid late detection in the draft."""
    tiling = TilingConfig(include_full_image=False)
    tiles = plan_tiles(512, 512, tiling)
    config = _cloud(tiling)
    repeated = (_ORIGINAL,) * MAX_POOL_CANDIDATES
    _, _, pool = resolve_cloud_replies_with_evidence(
        config, tiles, [ParsedReply(repeated, None, None, ())]
    )
    assert pool is not None
    assert pool.counts.raw_total == MAX_POOL_CANDIDATES
    assert pool.counts.nms_duplicate == MAX_POOL_CANDIDATES - 1
    extra = Detection("kernel", (50, 120, 75, 160), 0.6)
    primary, _, missing = resolve_cloud_replies_with_evidence(
        config, tiles, [ParsedReply((*repeated, extra), None, None, ())]
    )
    assert primary is not None
    assert primary.objects == (_ORIGINAL, extra)
    assert missing is None


def test_capture_respects_exact_scaled_tile_boundary_and_rejects_real_overflow() -> None:
    """A native 75-pixel crop shrunk to 73 pixels cannot round its far edge out of bounds."""
    tiling = TilingConfig(tile_size=75, overlap=25, include_full_image=False)
    tiles = plan_tiles(125, 75, tiling)
    view = encode_tile_view(Image.new("RGB", (125, 75)), tiles[1], 73)
    parsed = parse_reply(
        '{"objects":[{"label":"ear","box":[3,8,73,73]},{"label":"ear","box":[3,8,73.00001,73]}]}',
        view,
        {"ear": "ear"},
        "pixel",
    )
    assert parsed is not None
    assert len(parsed.objects) == 1
    assert parsed.objects[0].box[2:] == (125.0, 75.0)
    assert parsed.drops[0][0] == "out_of_bounds"
    _, _, pool = resolve_cloud_replies_with_evidence(_cloud(tiling), tiles, [_EMPTY, parsed])
    assert pool is not None
    assert replay_candidate_pool(pool, pool.policy).after.counts.kept == 1


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("schema_version", "2.0", "schema_version"),
        ("digest", "0" * 64, "checksum"),
        ("policy", SelectionPolicy(), "policy"),
        ("kept_ids", (), "counts"),
        ("kept_ids", ("cand-00006", "cand-00002", "cand-00002"), "partitioned"),
        ("kept_ids", ("cand-00006", "cand-00007", "cand-00005"), "partitioned"),
        ("tiles", (), "tiles"),
        ("extra", "unrelated", "extra"),
    ],
)
def test_invalid_recordings_are_rejected(field: str, value: object, reason: str) -> None:
    """Reject invalid partitions, unversioned contracts and changes to original policy."""
    with pytest.raises(ModelError, match=reason):
        CandidatePoolEvidence.model_validate({**_pool().model_dump(), field: value})


def test_kept_reference_cannot_point_to_a_suppressed_candidate() -> None:
    """Duplicate provenance stays within this recording's kept set."""
    pool = _pool()
    duplicate = pool.suppressed[-1].model_copy(update={"retained_id": "cand-00005"})
    with pytest.raises(ModelError, match="unknown retained"):
        CandidatePoolEvidence.model_validate(
            {**pool.model_dump(), "suppressed": (*pool.suppressed[:-1], duplicate)}
        )


def test_replay_rejects_unchecked_pydantic_objects() -> None:
    """In-memory copying must not bypass a digest or policy range check."""
    pool = _pool()
    with pytest.raises(ValidationError, match="Invalid candidate pool"):
        replay_candidate_pool(pool.model_copy(update={"candidates": ()}), pool.policy)
    with pytest.raises(ValidationError, match="selection policy"):
        replay_candidate_pool(pool, pool.policy.model_copy(update={"min_confidence": 1.01}))


@pytest.mark.parametrize(
    "updates",
    [
        {"scale": "whole"},
        {"tile_id": "other"},
        {"box": (390.0, 100.0, 513.0, 140.0)},
        {"box": (390.0, 100.0, 390.5, 140.0)},
        {"touches_internal_edge": True},
        {"touches_outer_edge": True},
        {"mirrored_iou": 0.1},
    ],
)
def test_replay_checks_observations_against_real_tiles_even_if_rehashed(
    updates: dict[str, object],
) -> None:
    """Changing the checksum cannot justify synthetic tile edges or invalid boxes."""
    pool = _pool()
    candidates = list(pool.candidates)
    candidates[1] = candidates[1].model_copy(update=updates)
    with pytest.raises(ValidationError, match="Candidate pool"):
        replay_candidate_pool(_reseal(pool, candidates=tuple(candidates)), pool.policy)


def test_replay_checks_full_tile_plan_even_with_no_candidates_for_missing_tiles() -> None:
    """Completeness covers planned windows independently of the number of their proposals."""
    tiles: tuple[TileWindow, ...] = plan_tiles(880, 512, _CONFIG)
    with pytest.raises(ValidationError, match="complete primary tile plan"):
        resolve_cloud_replies_with_evidence(_cloud(_CONFIG), tiles[:1], [_EMPTY])


def test_replay_recomputes_order_counters_and_suppression_even_when_rehashed() -> None:
    """A plausible checksum does not guarantee that the recorded algorithm agrees."""
    pool = _pool()
    changed = pool.suppressed[0].model_copy(update={"detail": "untrusted"})
    for drifted in (
        _reseal(pool, kept_ids=pool.kept_ids[::-1]),
        _reseal(pool, counts=pool.counts.model_copy(update={"nms_duplicate": 0})),
        _reseal(pool, suppressed=(changed, *pool.suppressed[1:])),
    ):
        with pytest.raises(ValidationError, match="cannot reproduce"):
            replay_candidate_pool(drifted, SelectionPolicy(min_confidence=1.0))
