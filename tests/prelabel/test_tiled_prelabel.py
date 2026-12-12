# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise overlapping tiled prelabeling, edge/containment gates, pool sweeps and mock runs."""

from __future__ import annotations

import base64
import io
import json
from typing import TYPE_CHECKING

import httpx
import pytest
from PIL import Image
from pydantic import ValidationError as PydanticValidationError

from datakeel.core.errors import ValidationError
from datakeel.core.prelabel_models import CloudModelConfig
from datakeel.core.prelabel_tiling_models import RawCandidate, SelectionPolicy, TilingConfig
from datakeel.core.production_catalog_models import ProductionModel
from datakeel.prelabel import (
    ParsedReply,
    audit_candidate_pool,
    call_views,
    encode_tile_view,
    image_estimate,
    open_client,
    parse_reply,
    plan_tiles,
    prepare_cloud_views,
    resolve_cloud_replies,
    run_estimate,
    select_candidates,
    touches_internal_edge,
    touches_outer_edge,
    use_transport,
)
from datakeel.storage.production_cloud_labeling import cloud_request, label_image

if TYPE_CHECKING:
    from pathlib import Path


def _cloud_config(
    *, tiling: TilingConfig | None = None, cross_check: bool = True
) -> CloudModelConfig:
    return CloudModelConfig(
        base_url="http://127.0.0.1:9999/v1",
        model="local-vision-v1",
        credential_env="FAKE_KEY",
        input_price=0.001,
        output_price=0.002,
        coordinate_space="pixel",
        max_image_side=512,
        cross_check=cross_check,
        tiling=tiling,
    )


def test_plan_tiles_covers_borders_without_padding_and_enforces_budget() -> None:
    """Generic tiler aligns trailing borders without invented pixels and rejects huge grids."""
    config = TilingConfig(tile_size=512, overlap=128, include_full_image=True, max_tiles=16)
    tiles = plan_tiles(1000, 900, config)
    assert tiles[0].tile_id == "whole"
    assert tiles[0].scale == "whole"
    tile_windows = [t for t in tiles if t.scale == "tile"]
    assert max(t.x + t.width for t in tile_windows) == 1000
    assert max(t.y + t.height for t in tile_windows) == 900
    assert all(t.width <= 512 and t.height <= 512 for t in tile_windows)

    small = plan_tiles(300, 200, config)
    assert len(small) == 1
    assert small[0].tile_id == "whole"

    tiny_budget = TilingConfig(tile_size=128, overlap=32, max_tiles=4)
    with pytest.raises(ValidationError, match="max_tiles"):
        plan_tiles(1024, 1024, tiny_budget)

    with pytest.raises(PydanticValidationError):
        TilingConfig(tile_size=256, overlap=256)


def test_tile_budget_is_checked_before_allocating_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject a dense grid before even its first window is constructed."""

    def unexpected_window(**fields: object) -> None:
        pytest.fail("An over-budget grid must not allocate windows")

    monkeypatch.setattr("datakeel.prelabel.tiling.TileWindow", unexpected_window)
    config = TilingConfig(tile_size=64, overlap=63)
    with pytest.raises(ValidationError, match=r"16265090 tiles.*max_tiles=36"):
        plan_tiles(4096, 4096, config)


@pytest.mark.parametrize("cross_check", [False, True])
def test_unknown_size_prices_whole_views_at_the_image_limit(*, cross_check: bool) -> None:
    """A full view may cost more than one native tile, including at maximum tile count."""
    tiling = TilingConfig(tile_size=256, overlap=64)
    config = _cloud_config(tiling=tiling, cross_check=cross_check)
    known = (1280, 1024)
    assert len(plan_tiles(*known, tiling)) == tiling.max_tiles
    unknown = run_estimate(config, 0, "USD", [(None, None)])
    actual = run_estimate(config, 0, "USD", [known])
    assert unknown.calls_per_image == actual.calls_per_image == 36 + int(cross_check)
    assert unknown.total >= actual.total
    assert unknown.upper_bound >= actual.upper_bound


def test_tiled_label_limit_only_applies_to_requested_boxes() -> None:
    """Classification can accept long IDs even when a provider adds unsolicited boxes."""
    model = ProductionModel(
        id="vision",
        name="vision",
        version="1",
        provider="cloud",
        capabilities=("classification", "box"),
        cloud=_cloud_config(tiling=TilingConfig(), cross_check=False),
    )
    kinds = frozenset({"box"})
    identifier = "x" * 129
    labels = {identifier: "Cat"}
    cloud_request(model, kinds, {identifier[:128]: "Cat"}, "fixture")
    plain = model.model_copy(update={"cloud": _cloud_config()})
    cloud_request(plain, kinds, labels, "fixture")
    with pytest.raises(ValidationError, match="128"):
        cloud_request(model, kinds, labels, "fixture")
    request = cloud_request(model, frozenset({"classification"}), labels, "fixture")
    response = {"labels": ["Cat"], "objects": [{"label": "Cat", "box": [1, 1, 32, 32]}]}

    def answer(_request: httpx.Request) -> httpx.Response:
        choices = [{"message": {"content": json.dumps(response)}}]
        return httpx.Response(200, json={"choices": choices})

    with Image.new("RGB", (80, 80)) as image:
        views, tiles = prepare_cloud_views(image, request.config)
    with httpx.Client(transport=httpx.MockTransport(answer)) as client:
        batch = call_views(request, "sample", views, tiles, client)
    assert batch.primary is not None
    assert batch.primary.labels == (identifier,)
    assert not batch.primary.objects
    assert batch.evidence is None
    assert len(batch.calls) == len(views)


def test_tiled_classification_needs_primary_whole_image_and_labels() -> None:
    """A crop cannot supply the whole image's labels, even when cross-checking is enabled."""
    config = _cloud_config(tiling=TilingConfig(include_full_image=False))
    model = ProductionModel(
        id="m",
        name="vision",
        version="1",
        provider="cloud",
        capabilities=("classification", "box"),
        cloud=config,
    )
    kinds = frozenset({"classification", "box"})
    lookup = {"cat": "cat"}
    with pytest.raises(ValidationError, match="include_full_image"):
        cloud_request(model, kinds, lookup, "fixture")
    whole, left, _ = plan_tiles(880, 512, TilingConfig())
    image = Image.new("RGB", (880, 512))
    full = encode_tile_view(image, whole, 512)
    tile = encode_tile_view(image, left, 512)
    assert parse_reply('{"objects":[]}', full, lookup, "pixel", kinds) is None
    assert parse_reply('{"labels":[]}', tile, lookup, "pixel", kinds) is None
    assert parse_reply('{"objects":[]}', tile, lookup, "pixel", kinds) is not None
    assert parse_reply('{"objects":[],"labels":[]}', full, lookup, "pixel", kinds) is not None


def test_all_primary_tiles_are_required_but_mirror_is_optional() -> None:
    """Only a full set of planned views can yield a draft and its image-level labels."""
    tiling = TilingConfig()
    config = _cloud_config(tiling=tiling)
    tiles = plan_tiles(880, 512, tiling)
    whole = ParsedReply((), ("cat",), 0.8, ())
    crop = ParsedReply((), ("dog",), 0.9, ())
    assert resolve_cloud_replies(config, tiles, [whole, crop]) == (None, None)
    assert resolve_cloud_replies(config, tiles, [whole, crop, None, whole]) == (None, whole)
    assert resolve_cloud_replies(config, tiles, [whole, crop, crop, None]) == (whole, None)


def test_internal_edge_exclusion_preserves_outer_image_slivers() -> None:
    """Boxes on interior tile seams are marked truncated; true image-border slivers survive."""
    cfg = TilingConfig(tile_size=512, overlap=128, include_full_image=False)
    tiles = plan_tiles(880, 512, cfg)
    assert len(tiles) == 2
    left_tile, right_tile = tiles[0], tiles[1]
    assert left_tile.x == 0
    assert right_tile.x == 368

    # Width 900 exceeds one stride (384), so three evenly spaced tiles keep overlap >= 128.
    three = plan_tiles(900, 512, cfg)
    assert [t.x for t in three] == [0, 194, 388]

    outer_sliver = (0.5, 40.0, 20.0, 90.0)
    assert touches_outer_edge(outer_sliver, left_tile, 2.0) is True
    assert touches_internal_edge(outer_sliver, left_tile, 2.0) is False

    seam_box = (490.0, 40.0, 511.0, 90.0)
    assert touches_internal_edge(seam_box, left_tile, 2.0) is True
    assert touches_internal_edge(seam_box, right_tile, 2.0) is False


def _sample_candidates() -> tuple[RawCandidate, ...]:
    return (
        RawCandidate(
            candidate_id="c-tile-kernel",
            label="kernel",
            box=(100.0, 100.0, 140.0, 140.0),
            confidence=0.92,
            tile_id="tile-0-0",
            scale="tile",
        ),
        RawCandidate(
            candidate_id="c-whole-dup",
            label="kernel",
            box=(101.0, 101.0, 139.0, 139.0),
            confidence=0.95,
            tile_id="whole",
            scale="whole",
        ),
        RawCandidate(
            candidate_id="c-leaky-contain",
            label="kernel",
            box=(100.0, 100.0, 140.0, 184.0),
            confidence=0.70,
            tile_id="tile-0-0",
            scale="tile",
        ),
        RawCandidate(
            candidate_id="c-parent-ear",
            label="ear",
            box=(80.0, 80.0, 260.0, 260.0),
            confidence=0.88,
            tile_id="whole",
            scale="whole",
        ),
        RawCandidate(
            candidate_id="c-large-same-label",
            label="kernel",
            box=(90.0, 90.0, 210.0, 210.0),
            confidence=0.60,
            tile_id="whole",
            scale="whole",
        ),
        RawCandidate(
            candidate_id="c-seam",
            label="kernel",
            box=(500.0, 100.0, 511.5, 140.0),
            confidence=0.90,
            tile_id="tile-0-0",
            scale="tile",
            touches_internal_edge=True,
        ),
        RawCandidate(
            candidate_id="c-low-score",
            label="kernel",
            box=(300.0, 300.0, 340.0, 340.0),
            confidence=0.15,
            tile_id="tile-0-0",
            scale="tile",
        ),
    )


def test_select_candidates_and_offline_audit_preserve_parent_part_nesting() -> None:
    """Selection enforces NMS and same-label containment while preserving cross-category nesting."""
    candidates = _sample_candidates()
    policy = SelectionPolicy(min_confidence=0.3, min_box_area=10.0)
    result = select_candidates(candidates, policy)
    kept_ids = {item.candidate_id for item in result.kept}
    # Finer tile kernel beats whole dup; leaky containment suppressed; ear & >2.2x box kept.
    assert kept_ids == {"c-tile-kernel", "c-parent-ear", "c-large-same-label"}
    assert result.counts.nms_duplicate == 1
    assert result.counts.containment_duplicate == 1
    assert result.counts.internal_edge_truncated == 1
    assert result.counts.low_confidence == 1

    audit = audit_candidate_pool(candidates, policy, thresholds=(0.0, 0.5, 0.8, 0.95))
    assert audit.raw_total == len(candidates)
    assert audit.tile_count == 2
    assert audit.score_min == pytest.approx(0.15)
    assert audit.score_max == pytest.approx(0.95)
    kept_curve = [point.kept_count for point in audit.sweep]
    assert kept_curve == sorted(kept_curve, reverse=True)


def test_tiled_cloud_estimate_and_tile_coordinate_offset(tmp_path: Path) -> None:
    """Tiled prelabel prices every tile view and maps tile boxes back to full-image pixels."""
    tiling = TilingConfig(tile_size=512, overlap=128, include_full_image=True)
    config = _cloud_config(tiling=tiling, cross_check=True)
    plain = _cloud_config(tiling=None, cross_check=True)
    assert image_estimate(config, 0.0, (880, 512)) > image_estimate(plain, 0.0, (880, 512))
    est = run_estimate(config, 0.0, "USD", [(880, 512)])
    assert est.calls_per_image == 4  # whole + 2 tiles + mirrored whole

    img_path = tmp_path / "dense.png"
    image = Image.new("RGB", (880, 512), (90, 100, 110))
    image.save(img_path)
    tiles = plan_tiles(880, 512, tiling)
    right_view = encode_tile_view(image, tiles[2], 512)
    reply_right = parse_reply(
        json.dumps(
            {"objects": [{"label": "kernel", "box": [100, 100, 140, 140], "confidence": 0.9}]}
        ),
        right_view,
        {"kernel": "lbl-k"},
        "pixel",
    )
    assert reply_right is not None
    assert reply_right.objects[0].box == pytest.approx((468.0, 100.0, 508.0, 140.0))


def _view_reply(request: httpx.Request) -> dict[str, object]:
    body = json.loads(request.content.decode())
    url = body["messages"][0]["content"][0]["image_url"]["url"]
    raw = base64.b64decode(url.split(",", 1)[1])
    with Image.open(io.BytesIO(raw)) as sent:
        px = sent.getpixel((10, 10))
        assert isinstance(px, tuple)
        r, g, b = int(px[0]), int(px[1]), int(px[2])
        is_tile = sent.height == 512
    if not is_tile and r > b:
        return {"objects": [{"label": "ear", "box": [10, 10, 490, 280], "confidence": 0.88}]}
    if not is_tile:
        return {"objects": [{"label": "ear", "box": [22, 10, 502, 280], "confidence": 0.86}]}
    if r > g:
        return {
            "objects": [
                {"label": "kernel", "box": [2, 50, 42, 90], "confidence": 0.91},
                {"label": "kernel", "box": [490, 100, 511, 140], "confidence": 0.85},
            ]
        }
    return {"objects": [{"label": "kernel", "box": [100, 100, 140, 140], "confidence": 0.93}]}


def test_tiled_cloud_end_to_end_label_image(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mocked tiled cloud run filters seam-truncated boxes while keeping border and parent boxes."""
    tiling = TilingConfig(tile_size=512, overlap=128, include_full_image=True)
    config = _cloud_config(tiling=tiling, cross_check=True)
    img_path = tmp_path / "dense.png"
    canvas = Image.new("RGB", (880, 512), (40, 220, 40))
    canvas.paste((220, 40, 40), (0, 0, 200, 512))
    canvas.paste((40, 40, 220), (680, 0, 880, 512))
    canvas.save(img_path)

    def open_sample(_key: str) -> Image.Image:
        return Image.open(img_path)

    monkeypatch.setattr("datakeel.storage.production_cloud_labeling.sample_image", open_sample)

    def handler(request: httpx.Request) -> httpx.Response:
        payload = _view_reply(request)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps(payload)}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 30},
            },
        )

    model = ProductionModel(
        id="m-tiled",
        name="tiled-vlm",
        version="1.0",
        provider="cloud",
        capabilities=("box",),
        currency="USD",
        cloud=config,
    )
    req = cloud_request(model, frozenset({"box"}), {"lbl-k": "kernel", "lbl-e": "ear"}, "k")
    with use_transport(httpx.MockTransport(handler)), open_client() as client:
        outcome = label_image(req, "sample-1", "storage-key", client)

    assert outcome.failure is None
    assert outcome.prediction is not None
    assert len(outcome.calls) == 4
    assert sum(call.view == "tile" for call in outcome.calls) == 2
    boxes = outcome.prediction.annotation.boxes
    assert boxes is not None
    assert len(boxes) == 3
    assert {box.category for box in boxes} == {"lbl-k", "lbl-e"}
