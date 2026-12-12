# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Check provider number ranges, billing and candidate exports across JSON runtimes."""

import json
from pathlib import Path

import httpx
import pytest
from PIL import Image
from pydantic import ValidationError

from datakeel.core.prelabel_replay_models import CandidatePoolEvidence
from datakeel.core.prelabel_tiling_models import TilingConfig
from datakeel.core.production_catalog_models import PrelabelRun
from datakeel.prelabel import (
    encode_view,
    parse_reply,
    plan_tiles,
    replay_candidate_pool,
    use_transport,
)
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
