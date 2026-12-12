# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""A local color and edge baseline for upright, unannotated source regions."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np
from PIL import Image
from PIL import __version__ as pillow_version

from datakeel.core.errors import ValidationError
from datakeel.core.image_orientation import ORIENTATION_TAG
from datakeel.core.vector_models import vector_hash
from datakeel.core.vector_results import VectorSample
from datakeel.core.vision_models import MAX_SOURCE_PIXELS

if TYPE_CHECKING:
    from numpy.typing import NDArray

    from datakeel.annotation_qa.prelabel_crosscheck import Box

_SIDE = 32
_GRID = 4
_CELL = _SIDE // _GRID
_BINS = 8
_XYXY = 4


def appearance_digest() -> str:
    """Identify this handcrafted descriptor and its pixel and numeric conventions."""
    return vector_hash(
        {
            "encoder": "region-rgb-hog-v2",
            "pixels": "upright-white-u16-full-range-rgb-xyxy-outward-bilinear",
            "features": "cell-rgb-unit-bias-luma-unsigned-linear-bins-branch-l2-f32",
            "resize": _SIDE,
            "grid": _GRID,
            "bins": _BINS,
            "pillow": pillow_version,
            "numpy": np.__version__,
        }
    )


def visible_rgb(upright: Image.Image) -> Image.Image:
    """Composite transparency on white and preserve unsigned 16-bit grayscale contrast."""
    if upright.mode.startswith("I;16"):
        # The full unsigned range maps to [0, 255] with rounding and no integer overflow.
        gray = np.asarray(upright, dtype=np.uint32)
        pixels = ((gray + 128) // 257).astype(np.uint8)
        transparent = upright.info.get("transparency")
        if isinstance(transparent, int):
            pixels[gray == transparent] = 255
        with Image.fromarray(pixels) as reduced:
            return reduced.convert("RGB")
    if upright.mode in {"I", "F"}:
        message = "appearance_requires_defined_pixel_range"
        raise ValidationError(message)
    if "A" in upright.getbands() or "transparency" in upright.info:
        with upright.convert("RGBA") as rgba, Image.new("RGBA", upright.size, "white") as canvas:
            canvas.alpha_composite(rgba)
            return canvas.convert("RGB")
    return upright.convert("RGB")


def _coordinate(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _bounds(image: Image.Image, box: tuple[float, ...]) -> tuple[int, int, int, int]:
    if not 0 < image.width * image.height <= MAX_SOURCE_PIXELS:
        msg = "appearance_image_limit"
        raise ValidationError(msg)
    if image.mode != "RGB" or image.getexif().get(ORIENTATION_TAG, 1) != 1:
        msg = "appearance_requires_upright_rgb"
        raise ValidationError(msg)
    if len(box) != _XYXY or not all(map(_coordinate, box)):
        msg = "appearance_invalid_box"
        raise ValidationError(msg)
    x1, y1, x2, y2 = box
    if not (0 <= x1 < x2 <= image.width and 0 <= y1 < y2 <= image.height):
        msg = "appearance_box_out_of_bounds"
        raise ValidationError(msg)
    return math.floor(x1), math.floor(y1), math.ceil(x2), math.ceil(y2)


def _unit(values: NDArray[np.float64]) -> NDArray[np.float64]:
    norm = math.sqrt(float(np.square(values).sum()))
    return values / norm if norm else values


def _edge_histograms(gray: NDArray[np.float64]) -> NDArray[np.float64]:
    """Vote by gradient strength into adjacent cyclic bins, ignoring contrast polarity."""
    padded = np.pad(gray, 1, mode="edge")
    dx = padded[1:-1, 2:] - padded[1:-1, :-2]
    dy = padded[2:, 1:-1] - padded[:-2, 1:-1]
    strength = np.hypot(dx, dy)
    angle = np.mod(np.arctan2(dy, dx), math.pi) * (_BINS / math.pi)
    lower = np.floor(angle).astype(np.intp)
    fraction = angle - lower
    y, x = np.indices(gray.shape)
    start = (y // _CELL * _GRID + x // _CELL) * _BINS
    bins = _GRID * _GRID * _BINS
    left = np.bincount((start + lower % _BINS).ravel(), (strength * (1 - fraction)).ravel(), bins)
    right = np.bincount((start + (lower + 1) % _BINS).ravel(), (strength * fraction).ravel(), bins)
    return _unit(left + right)


def encode_appearance(image: Image.Image, box: Box) -> tuple[float, ...]:
    """Encode a raw display-frame crop into 177 coordinates for cosine ranking.

    The caller supplies the original RGB pixels after EXIF correction. Reject out-of-bounds
    edges before outward rounding. Isolate the crop before resampling so outside colors
    cannot bleed into it. This measures appearance only, with no learned semantic model.
    """
    with (
        image.crop(_bounds(image, box)) as region,
        region.resize((_SIDE, _SIDE), Image.Resampling.BILINEAR) as patch,
    ):
        rgb = np.asarray(patch, dtype=np.float64) / 255.0
        gray = np.asarray(patch.convert("L"), dtype=np.float64)
    cells = rgb.reshape(_GRID, _CELL, _GRID, _CELL, 3).mean(axis=(1, 3))
    # One fixed bias preserves brightness information and keeps a black crop nonzero.
    colors = _unit(np.append(cells.ravel(), 1.0))
    combined = np.concatenate((colors, _edge_histograms(gray)))
    return VectorSample.round_f32(tuple(float(value) for value in combined))
