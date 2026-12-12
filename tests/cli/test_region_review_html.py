# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise the standalone human-review document at its data and markup boundaries."""

import json
from base64 import b64decode, b64encode
from hashlib import sha256
from io import BytesIO

import pytest
from PIL import Image

from datakeel.annotation_qa.hard_examples import select_hard_examples
from datakeel.cli.blind_reviews import BlindTemplate, ReviewDocument, blind_template
from datakeel.cli.region_review_html import render_review
from datakeel.core.hard_example_models import HardExampleReport, HardExampleRequest, HardExampleRow


def _crop(color: str) -> bytes:
    with Image.new("RGB", (16, 8), color) as image, BytesIO() as result:
        image.save(result, format="JPEG")
        return result.getvalue()


def _report(*regions: str) -> HardExampleReport:
    request = HardExampleRequest(
        schema_version="1",
        dataset_id="field-data",
        version_id="trial-1",
        encoder_digest="f" * 64,
        confirmed_seed_ids=("seed",),
        budget=2,
        rows=tuple(
            HardExampleRow(
                region_id=key,
                sample_id=f"private-image-{index}",
                source_group=f"source-{index}",
                duplicate_group=f"group-{index}",
                content_revision=sha256(key.encode()).hexdigest(),
                split="train",
                encoder_digest="f" * 64,
                vector=(1.0, float(index)),
                risk_score=0.25,
            )
            for index, key in enumerate(("seed", *regions))
        ),
    )
    return select_hard_examples(request)


def _template(*regions: str) -> BlindTemplate:
    return blind_template(_report(*regions))[0]


def _read(document: str) -> tuple[BlindTemplate, tuple[bytes, ...]]:
    start = '<script id="pack" type="application/json">'
    payload = document.partition(start)[2].partition("</script>")[0]
    data = json.loads(payload)
    assert set(data) == {"template", "images"}
    template = BlindTemplate.model_validate_json(b64decode(data["template"]), strict=True)
    return template, tuple(b64decode(value, validate=True) for value in data["images"])


def test_blind_form_keeps_ids_private_and_pairs_crops_in_template_order() -> None:
    """Even after base64 decoding, the document must expose no source IDs or content hashes."""
    crops = {'猫</script><img/src=x/onerror="alert(1)">': _crop("red"), "crop-02": _crop("blue")}
    report = _report(*crops)
    template, private_order = blind_template(report)
    assert set(private_order) == crops.keys()
    images = tuple(crops[key] for key in private_order)
    page = render_review(template, images)
    assert _read(page) == (template, images)
    decoded = template.model_dump_json()
    assert template.schema_version == "blind-1"
    assert template.selection_digest == report.selection_digest
    assert len({row.slot for row in template.rows}) == len(crops)
    assert all(
        set(slot.model_dump()) == {"slot", "error_id", "review_ms", "cost_nanos"}
        for slot in template.rows
    )
    assert page.count("<script") == page.count("</script>") == 2
    assert page.count("<img") == 1
    assert template.selection_digest not in page
    for key in crops:
        assert key not in page + decoded
        assert sha256(key.encode()).hexdigest() not in page + decoded
    for field in (
        "strategy",
        "risk_score",
        "nearest_seed_id",
        "vector",
        "sample_id",
        "region_id",
        "content_revision",
        "request_digest",
        "private-image-",
        report.request_digest,
    ):
        assert field not in page + decoded
    assert '<html lang="zh-CN">' in page
    assert "局部盲审" in page
    assert "Blind region review" in page
    assert '<button id="download" disabled' in page
    assert 'link.download = "reviews.json"' in page
    assert "if (answers.some(missing)) return;" in page


def test_only_hash_pinned_code_runs_and_no_external_source_is_needed() -> None:
    """The policy must match the exact UTF-8 bytes of both embedded blocks."""
    page = render_review(_template("private-id"), (_crop("green"),))
    for rule in (
        "default-src 'none'",
        "img-src data:",
        "connect-src 'none'",
        "base-uri 'none'",
        "form-action 'none'",
    ):
        assert rule in page
    for tag in ("script", "style"):
        block = page.split(f"<{tag}>")[1].split(f"</{tag}>")[0]
        digest = b64encode(sha256(block.encode()).digest()).decode()
        assert f"{tag}-src 'sha256-{digest}'" in page
    for forbidden in (
        "unsafe-inline",
        "unsafe-eval",
        "http://",
        "https://",
        "localStorage",
        "sessionStorage",
        "innerHTML",
        "document.write",
        "fetch(",
    ):
        assert forbidden not in page


def test_a_slot_collision_must_not_silently_drop_an_image(monkeypatch: pytest.MonkeyPatch) -> None:
    """A duplicate anonymous handle cannot represent two different review decisions."""
    report = _report("crop-01", "crop-02")

    def collide(_key: bytes, _data: bytes, _algorithm: str) -> bytes:
        return bytes(32)

    monkeypatch.setattr("datakeel.cli.blind_reviews.hmac.digest", collide)
    with pytest.raises(ValueError, match="distinct"):
        blind_template(report)


def test_review_pack_supports_an_empty_selection_and_rejects_missing_or_extra_crops() -> None:
    """An empty review is valid only for an empty queue, with its selection digest intact."""
    blank, images = _read(render_review(_template(), ()))
    empty = ReviewDocument.model_validate_json(blank.model_dump_json(), strict=True).resolve(
        _report()
    )
    assert empty.selection_digest == blank.selection_digest
    assert empty.rows == images == ()
    with pytest.raises(ValueError, match="one image"):
        render_review(_template("missing"), ())
    with pytest.raises(ValueError, match="one image"):
        render_review(_template(), (_crop("blue"),))
    with pytest.raises(ValueError, match="JPEG"):
        render_review(_template("bad"), (b"<svg></svg>",))
