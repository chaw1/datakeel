# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise local appearance retrieval with generated source pixels and no model calls."""

import hashlib
import math
from typing import Literal, cast

import pytest
from PIL import Image, ImageDraw, ImageOps

from datakeel.annotation_qa import region_appearance
from datakeel.annotation_qa.hard_examples import select_hard_examples
from datakeel.annotation_qa.prelabel_crosscheck import Box
from datakeel.annotation_qa.region_appearance import appearance_digest, encode_appearance
from datakeel.core.errors import ValidationError
from datakeel.core.hard_example_models import (
    HardExamplePick,
    HardExampleRequest,
    HardExampleRow,
)
from datakeel.core.image_orientation import ORIENTATION_TAG

_FIELD = (0, 0, 256, 224)
_REGION = (36, 42, 100, 106)


def _stripes(
    background: str, direction: Literal["horizontal", "vertical"], shift: int = 0
) -> Image.Image:
    image = Image.new("RGB", (256, 224), background)
    draw = ImageDraw.Draw(image)
    draw.rectangle((36, 42, 99, 105), fill="black")
    for position in range(shift, 64, 8):
        if direction == "vertical":
            draw.rectangle((36 + position, 42, 39 + position, 105), fill="white")
        else:
            draw.rectangle((36, 42 + position, 99, 45 + position), fill="white")
    return image


def _ranking(images: dict[str, Image.Image], box: Box) -> tuple[HardExamplePick, ...]:
    encoder = appearance_digest()
    batch = HardExampleRequest(
        schema_version="1",
        dataset_id="synthetic-stripes",
        version_id="v1",
        encoder_digest=encoder,
        confirmed_seed_ids=("query",),
        budget=2,
        rows=tuple(
            HardExampleRow(
                region_id=name,
                sample_id=f"image-{name}",
                content_revision=hashlib.sha256(image.tobytes()).hexdigest(),
                source_group=f"capture-{name}",
                duplicate_group=f"cluster-{name}",
                split="train",
                encoder_digest=encoder,
                vector=encode_appearance(image, box),
                risk_score=0.0,
            )
            for name, image in images.items()
        ),
    )
    report = select_hard_examples(batch)
    return next(item.picks for item in report.strategies if item.strategy == "similarity")


def test_local_pattern_retrieval_reverses_background_driven_image_ranking() -> None:
    """With the same pixels, crop matching finds shifted stripes while the whole field misses."""
    images = {
        "query": _stripes("white", "vertical"),
        "same-pattern": _stripes("black", "vertical", 1),
        "same-background": _stripes("white", "horizontal"),
    }
    scene_first, scene_second = _ranking(images, _FIELD)
    assert (scene_first.region_id, scene_second.region_id) == ("same-background", "same-pattern")
    assert scene_first.similarity > 0.95
    assert scene_second.similarity < 0.7
    crop_first, crop_second = _ranking(images, _REGION)
    assert (crop_first.region_id, crop_second.region_id) == ("same-pattern", "same-background")
    assert crop_first.similarity > 0.99
    assert crop_second.similarity == pytest.approx(0.5, abs=0.01)
    assert _ranking(images, _REGION) == (crop_first, crop_second)


def test_outward_rounding_isolated_from_neighbor_pixels_and_image_metadata() -> None:
    """Bilinear resampling must operate on the crop alone, preserving the source unchanged."""
    first = _stripes("red", "vertical")
    second = _stripes("green", "vertical")
    original = first.tobytes()
    second.info["comment"] = "irrelevant metadata"
    expected = encode_appearance(first, _REGION)
    assert encode_appearance(second, (36.9, 42.8, 99.1, 105.1)) == expected
    assert encode_appearance(first, (37, 43, 99, 105)) != expected
    assert first.tobytes() == original


def test_black_color_bias_and_single_pixel_at_the_last_corner() -> None:
    """Preserve a nonzero finite black descriptor and distinguish identical shapes by color."""
    image = Image.new("RGB", (2, 2), "black")
    image.putpixel((1, 1), (255, 0, 0))
    image.putpixel((1, 0), (0, 0, 255))
    black = encode_appearance(image, (0, 0, 1, 1))
    red = encode_appearance(image, (1, 1, 2, 2))
    blue = encode_appearance(image, (1, 0, 2, 1))
    assert len(black) == len(red) == len(blue) == 177
    assert all(math.isfinite(v) for v in (*black, *red, *blue))
    assert math.hypot(*black) == 1
    assert black[48] == 1
    assert red[0] > 0
    assert red[2] == 0
    assert blue[0] == 0
    assert blue[2] > 0
    assert red[49:] == blue[49:] == black[49:] == (0.0,) * 128


def test_unsigned_direction_votes_preserve_contrast_reversal_and_spatial_layout() -> None:
    """An oblique linear ramp splits edge strength between two neighboring orientations."""
    ramp = bytes(2 * x + y for y in range(32) for x in range(32))
    image = Image.frombytes("L", (32, 32), ramp).convert("RGB")
    box = (0, 0, 32, 32)
    original = encode_appearance(image, box)
    inverted = encode_appearance(ImageOps.invert(image), box)
    assert original[:48] != inverted[:48]
    assert original[49:] == pytest.approx(inverted[49:], abs=1e-7)
    interior = original[49 + 5 * 8 : 49 + 6 * 8]
    assert interior[1] > interior[2] > 0
    assert sum(value > 0 for value in interior) == 2
    assert math.hypot(*original[49:]) == pytest.approx(1.0)


@pytest.mark.parametrize(
    "invalid",
    [
        (-0.01, 0, 1, 2),
        (0, -0.01, 1, 2),
        (0, 0, 2.01, 1),
        (0, 0, 1, 2.01),
        (0, 0, 0, 1),
        (1, 1, 2, 0),
        (0, 0, math.nan, 1),
        (0, 0, 1, math.inf),
        (0, 0, True, 1),
        (0, "0", 1, 1),
        (0, 0, 2),
    ],
)
def test_malformed_or_outside_box_is_never_clipped(invalid: object) -> None:
    """Validate floating coordinates before rounding or invoking Pillow crop padding."""
    with pytest.raises(ValidationError, match=r"appearance_.*box"):
        encode_appearance(Image.new("RGB", (2, 2)), cast("Box", invalid))


def test_reject_wrong_pixel_frame_or_oversized_source(monkeypatch: pytest.MonkeyPatch) -> None:
    """Require display-oriented RGB input and check the full source even for a small target."""
    image = _stripes("black", "vertical")
    image.getexif()[ORIENTATION_TAG] = 6
    with pytest.raises(ValidationError, match="upright_rgb"):
        encode_appearance(image, _REGION)
    with pytest.raises(ValidationError, match="upright_rgb"):
        encode_appearance(image.convert("RGBA"), _REGION)
    upright = ImageOps.exif_transpose(image)
    assert encode_appearance(upright, (0, 0, 224, 256))
    monkeypatch.setattr(region_appearance, "MAX_SOURCE_PIXELS", 1)
    with pytest.raises(ValidationError, match="image_limit"):
        encode_appearance(upright, (0, 0, 1, 1))


def test_fingerprint_pins_the_pixel_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    """Generated descriptors remain in an explicit versioned numerical space."""
    actual = appearance_digest()
    assert len(actual) == 64
    assert actual == appearance_digest()
    monkeypatch.setattr(region_appearance, "pillow_version", "changed")
    assert actual != appearance_digest()


def test_visible_pixels_ignore_transparent_source_colors() -> None:
    """Hidden RGB values cannot become visible in either selection or the blind form."""
    with Image.new("RGBA", (3, 1)) as source:
        source.putdata([(255, 0, 0, 0), (0, 0, 255, 128), (16, 32, 48, 255)])
        with region_appearance.visible_rgb(source) as rgb:
            assert rgb.getpixel((0, 0)) == (255, 255, 255)
            assert rgb.getpixel((1, 0)) == (127, 127, 255)
            assert rgb.getpixel((2, 0)) == (16, 32, 48)
    with Image.new("P", (2, 1)) as indexed:
        indexed.putpalette([200, 40, 50, 0, 80, 160])
        indexed.info["transparency"] = 0
        indexed.putpixel((1, 0), 1)
        with region_appearance.visible_rgb(indexed) as rgb:
            assert rgb.getpixel((0, 0)) == (255, 255, 255)
            assert rgb.getpixel((1, 0)) == (0, 80, 160)


def test_unsigned_grayscale_scales_instead_of_saturating() -> None:
    """Maintain absolute intensity without picking a different range for each crop."""
    with Image.new("I;16", (4, 1)) as gray:
        for i, value in enumerate((0, 256, 32768, 65535)):
            gray.putpixel((i, 0), value)
        with region_appearance.visible_rgb(gray) as rgb:
            assert [rgb.getpixel((i, 0)) for i in range(4)] == [(v, v, v) for v in (0, 1, 128, 255)]
        gray.info["transparency"] = 256
        with region_appearance.visible_rgb(gray) as rgb:
            assert rgb.getpixel((1, 0)) == (255, 255, 255)
    with Image.new("F", (1, 1)) as floats, pytest.raises(ValidationError, match="pixel_range"):
        region_appearance.visible_rgb(floats)


def test_edge_alignment_cancels_small_translations_without_context_leakage() -> None:
    """Two off-centre copies agree in aligned mode even when their surroundings differ."""
    box = (16.0, 16.0, 144.0, 144.0)

    def code(dx: int, dy: int, background: str, *, align: bool) -> tuple[float, ...]:
        with Image.new("RGB", (160, 160), background) as source:
            source.paste((250, 250, 250), (16, 16, 144, 144))
            source.paste((0, 0, 128), (48 + dx, 44 + dy, 112 + dx, 116 + dy))
            source.paste((250, 250, 250), (60 + dx, 56 + dy, 100 + dx, 104 + dy))
            return encode_appearance(source, box, align_edges=align)

    baseline = code(0, 0, "red", align=False)
    assert baseline != code(8, -9, "red", align=False)
    assert code(8, -9, "red", align=True) == code(-4, 7, "green", align=True)
    assert code(8, -9, "red", align=True) == code(8, -9, "yellow", align=True)
    assert code(8, -9, "red", align=True) == baseline
    assert code(18, 0, "red", align=True) != baseline
    assert appearance_digest() != appearance_digest(align_edges=True)


def test_alignment_is_stable_on_uniform_or_single_axis_images() -> None:
    """A constant axis has no estimated shift and a blank region is still encodable."""
    with Image.new("RGB", (128, 128), "white") as original:
        box = (0.0, 0.0, 128.0, 128.0)
        assert encode_appearance(original, box) == encode_appearance(
            original, box, align_edges=True
        )
        original.paste((0, 0, 0), (32, 0, 64, 128))
        first = encode_appearance(original, box, align_edges=True)
        unaligned = encode_appearance(original, box)
        original.paste((255, 255, 255), (0, 0, 128, 128))
        original.paste((0, 0, 0), (64, 0, 96, 128))
        assert unaligned != encode_appearance(original, box)
        assert first == encode_appearance(original, box, align_edges=True)
        with original.transpose(Image.Transpose.ROTATE_90) as horizontal:
            assert first != encode_appearance(horizontal, box, align_edges=True)
