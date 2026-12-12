# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Check provider number ranges, billing and candidate exports across JSON runtimes."""

import json
import math
from pathlib import Path

import httpx
import pytest
from PIL import Image
from pydantic import ValidationError

from datakeel.core.prelabel_replay_models import CandidatePoolEvidence
from datakeel.core.prelabel_tiling_models import TilingConfig
from datakeel.core.production_catalog_models import PrelabelRun
from datakeel.prelabel import (
    ParsedReply,
    encode_tile_view,
    encode_view,
    parse_reply,
    plan_tiles,
    replay_candidate_pool,
    use_transport,
)
from datakeel.prelabel.parse import Detection, source_box
from datakeel.prelabel.tiling import merge_with_candidates
from datakeel.storage.database import Database
from datakeel.storage.production_queries import list_revisions
from tests.prelabel_support import (
    CREDENTIAL_ENV,
    FIXTURE_CREDENTIAL,
    cloud_model,
    seed_cloud_project,
)
from tests.workbench_helpers import run_action


def test_oversized_coordinate_preserves_valid_boxes_and_billing(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unrepresentable integer in one box must not discard the rest of a paid batch."""
    monkeypatch.setenv(CREDENTIAL_ENV, FIXTURE_CREDENTIAL)
    project, (task,) = seed_cloud_project(db, tmp_path / "images", count=1)
    model = cloud_model(tiling={"tile_size": 80, "overlap": 16}, cross_check=False)
    run_action(db, "register_model", {"model": model})

    def answer(_request: httpx.Request) -> httpx.Response:
        text = json.dumps(
            {
                "objects": [
                    {"label": "Cat", "box": [100, 100, 400, 400], "confidence": 0.8},
                    {"label": "Cat", "box": [100, 100, 10**400, 400]},
                ]
            }
        )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": text}}],
                "usage": {"prompt_tokens": 15, "completion_tokens": 35},
            },
        )

    with use_transport(httpx.MockTransport(answer)):
        result = run_action(
            db, "run_prelabel", {"project_id": project.id, "model_id": "vision", "budget": 100}
        )
    run = PrelabelRun.model_validate(result.root)
    assert (run.completed_images, run.failed_images) == (1, 0)
    assert [item.reason for item in run.dropped] == ["malformed"] * 3
    assert (run.input_tokens, run.output_tokens) == (45, 105)
    assert run.cost == pytest.approx((45 * 0.2 + 105 * 2.0) / 1000)
    (revision,) = list_revisions(db, task.id)
    assert revision.candidate_pool_status == "available"
    assert revision.annotation.boxes


@pytest.mark.parametrize("digits", [401, 5000])
def test_oversized_confidences_remain_unknown_in_complete_and_salvaged_replies(digits: int) -> None:
    """Scores above the float range cannot become a clamped, high-confidence observation."""
    view = encode_view(Image.new("RGB", (80, 80)), 80)
    huge = "9" * digits
    row = '{"label":"Cat","box":[1,2,10,20],"confidence":' + huge + "}"
    text = '{"labels":[12],"labels_confidence":-' + huge + ',"objects":[' + row + "]}"
    for wire in (text, text[:-2]):
        parsed = parse_reply(wire, view, {"cat": "cat"}, "pixel")
        assert parsed is not None
        assert parsed.labels_confidence is None
        (item,) = parsed.objects
        assert item.confidence is None
        if wire == text:
            assert parsed.drops == (("unknown_label", "12"),)
        else:
            assert parsed.drops[0][0] == "malformed"


@pytest.mark.parametrize("threshold", [-0.0, 0.6])
def test_browser_number_roundtrip_preserves_checksums_and_reasons(threshold: float) -> None:
    """Export both kept and suppressed zero scores, keeping ordinary digest checks intact."""
    config = TilingConfig(min_confidence=threshold, min_box_area=-0.0)
    tiles = plan_tiles(80, 80, config)
    parsed = parse_reply(
        '{"objects":[{"label":"Cat","box":[0,0,10,20],"confidence":-0.0}]}',
        encode_view(Image.new("RGB", (80, 80)), 80),
        {"cat": "cat-0.0"},
        "pixel",
    )
    assert parsed is not None
    _, selection, candidates = merge_with_candidates(tiles, [parsed], config)
    pool = CandidatePoolEvidence.capture(config, tiles, candidates, selection)
    # JSON.stringify drops the sign of numeric zero but leaves strings untouched.
    wire = json.loads(pool.model_dump_json(), parse_float=lambda token: float(token) or 0)
    restored = CandidatePoolEvidence.model_validate_json(json.dumps(wire), strict=True)
    replay = replay_candidate_pool(restored, restored.policy)
    assert replay.before == replay.after == selection
    if threshold > 0:
        assert selection.suppressed[0].detail == "confidence=0.000"
    else:
        assert selection.kept[0].label == "cat-0.0"
    wire["candidates"][0]["confidence"] = 0.00001
    with pytest.raises(ValidationError, match="checksum"):
        CandidatePoolEvidence.model_validate_json(json.dumps(wire), strict=True)


@pytest.mark.parametrize("sent_side", [200, 73])
def test_integral_normalized_boxes_survive_size_and_area_gates(sent_side: int) -> None:
    """Map 1x20 and 20x20 boxes exactly, even after shrinking the provider view."""
    config = TilingConfig(min_box_area=400)
    tiles = plan_tiles(200, 200, config)
    view = encode_view(Image.new("RGB", (200, 200)), sent_side)
    parsed = parse_reply(
        '{"objects":[{"label":"cat","box":[35,0,40,100]},{"label":"cat","box":[45,0,145,100]}]}',
        view,
        {"cat": "cat"},
        "normalized_1000",
    )
    assert parsed is not None
    assert not parsed.drops
    assert [item.box for item in parsed.objects] == [(7, 0, 8, 20), (9, 0, 29, 20)]
    _, selection, candidates = merge_with_candidates(tiles, [parsed], config)
    pool = CandidatePoolEvidence.capture(config, tiles, candidates, selection)
    assert pool.kept_ids == ("cand-00002",)
    assert pool.counts.small_area == 1
    replay = replay_candidate_pool(pool, pool.policy.model_copy(update={"min_box_area": 20.0}))
    assert replay.before == selection
    assert [change.candidate.candidate_id for change in replay.restored] == ["cand-00001"]


def test_normalized_coordinates_use_mirrored_tile_grid_and_strict_bounds() -> None:
    """Both axes use the native tile extent, and invalid grid values cannot round in."""
    config = TilingConfig(tile_size=200, overlap=40, include_full_image=False)
    tile = plan_tiles(360, 100, config)[1]
    view = encode_tile_view(Image.new("RGB", (360, 100)), tile, 73, mirrored=True)
    expected = (167, 9, 168, 29)
    assert source_box((960, 90, 965, 290), view, "normalized_1000") == (expected, "")
    assert source_box((0.96, 0.09, 0.965, 0.29), view, "normalized_1") == (expected, "")
    for box in (
        (0, 0, math.nextafter(1000, math.inf), 1000),
        (0, math.nextafter(0, -math.inf), 1000, 1000),
    ):
        assert source_box(box, view, "normalized_1000") == (None, "out_of_bounds")
    assert source_box((960, 90, 964.999, 290), view, "normalized_1000") == (None, "degenerate")
    almost = (35, 0, math.nextafter(40, 0), 100)
    assert source_box(almost, view._replace(mirrored=False), "normalized_1000") == (
        None,
        "degenerate",
    )


def test_pixel_grid_maps_partial_extent_before_dividing() -> None:
    """An interior edge at pixel 55 of a 66-pixel view maps to native pixel 60."""
    view = encode_view(Image.new("RGB", (72, 72)), 66)
    assert source_box((0, 0, 55, 55), view, "pixel") == ((0, 0, 60, 60), "")
    native = encode_view(Image.new("RGB", (72, 72)), 72)
    narrow = (math.nextafter(0, 1), 0, 1, 3)
    assert source_box(narrow, native, "pixel") == (None, "degenerate")


def test_replay_keeps_preexisting_fractional_edges_and_decisions() -> None:
    """An old pool stores native floats, not grid positions to be reinterpreted."""
    config = TilingConfig(min_box_area=400)
    tiles = plan_tiles(200, 200, config)
    previous = Detection("cat", (9, 0, math.nextafter(29, 0), 20), 0.8)
    reply = ParsedReply((previous,), None, None, ())
    _, selected, raw = merge_with_candidates(tiles, [reply], config)
    pool = CandidatePoolEvidence.capture(config, tiles, raw, selected)
    saved = CandidatePoolEvidence.model_validate_json(pool.model_dump_json(), strict=True)
    replay = replay_candidate_pool(saved, saved.policy)
    assert replay.before == replay.after == selected
    assert replay.after.counts.small_area == 1
    assert not replay.restored
