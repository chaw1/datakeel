# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Validate untrusted model JSON into source-pixel boxes and labels, recording every drop.

Check and unmirror coordinates in the provider's grid, then project once into native
pixels. Out-of-bounds and degenerate boxes are dropped with a reason.
"""

import json
import math
from fractions import Fraction
from typing import NamedTuple, cast

from pydantic import JsonValue

from datakeel.core.transcription_models import CoordinateSpace
from datakeel.prelabel.images import SentImage

Box = tuple[float, float, float, float]
_MIN_SIDE = 1
BOX_KEYS = ("box", "bbox_2d", "bbox")


class Detection(NamedTuple):
    """One allowed-label box in source pixels with the model's own probability."""

    label: str
    box: Box
    confidence: float | None


class ParsedReply(NamedTuple):
    """Everything usable in one reply, plus what was discarded and why."""

    objects: tuple[Detection, ...]
    labels: tuple[str, ...] | None
    labels_confidence: float | None
    drops: tuple[tuple[str, str], ...]


def _wire_integer(token: str) -> int | float:
    # Oversized integers follow the same finite checks as overflowing exponents.
    # Keep ordinary integers intact for diagnostics such as an unknown numeric label.
    value = float(token)
    return int(token) if math.isfinite(value) else value


def _document(text: str) -> dict[str, JsonValue] | None:
    """Find the first whole reply document; a bare list of objects counts as ``objects``."""
    decoder = json.JSONDecoder(parse_int=_wire_integer)
    for index, char in enumerate(text):
        if char not in "{[":
            continue
        try:
            value = cast("JsonValue", decoder.raw_decode(text, index)[0])
        except ValueError:
            continue
        if isinstance(value, dict) and ("objects" in value or "labels" in value):
            return value
        if isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
            return {"objects": value}
    return None


def _salvage(text: str) -> list[JsonValue]:
    """Recover each complete object from a cut-off or malformed reply, in order."""
    decoder = json.JSONDecoder(parse_int=_wire_integer)
    found: list[JsonValue] = []
    index = text.find("{")
    while index != -1:
        try:
            decoded, end = decoder.raw_decode(text, index)
        except ValueError:
            index = text.find("{", index + 1)
            continue
        value = cast("JsonValue", decoded)
        if isinstance(value, dict) and "label" in value and _box_value(value) is not None:
            found.append(value)
            index = text.find("{", end)
        else:
            index = text.find("{", index + 1)
    return found


def _box_value(row: dict[str, JsonValue]) -> JsonValue:
    """Read the box under the requested key or the common ``bbox_2d`` / ``bbox`` aliases."""
    for key in BOX_KEYS:
        if key in row:
            return row[key]
    return None


def _probability(value: JsonValue) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    # Keep the formatted suppression reason identical after browsers serialize -0 as 0.
    return 0.0 if value <= 0 else min(float(value), 1.0)


def _label(value: JsonValue, lookup: dict[str, str]) -> str | None:
    return lookup.get(value.strip().casefold()) if isinstance(value, str) else None


def _coordinates(value: JsonValue) -> Box | None:
    if not isinstance(value, list) or len(value) != 4:  # noqa: PLR2004  # xyxy
        return None
    numbers = [
        item for item in value if isinstance(item, int | float) and not isinstance(item, bool)
    ]
    if len(numbers) != 4 or not all(math.isfinite(item) for item in numbers):  # noqa: PLR2004
        return None
    return (float(numbers[0]), float(numbers[1]), float(numbers[2]), float(numbers[3]))


def source_box(raw: Box, view: SentImage, space: CoordinateSpace) -> tuple[Box | None, str]:
    """Map one model box to source pixels, or return the drop reason."""
    # Normalized coordinates span a square grid even for a rectangular, resized tile.
    if space != "pixel":
        units = 1000 if space == "normalized_1000" else 1
        view = view._replace(width=units, height=units)
    # Preserve decimal grid positions through mirroring and scaling. For example,
    # 35 / 1000 * 200 in binary floats makes [35, 40] narrower than one pixel.
    x1, y1, x2, y2 = (Fraction(str(value)) for value in raw)
    if x2 <= x1 or y2 <= y1:
        return None, "degenerate"
    if x1 < 0 or y1 < 0 or x2 > view.width or y2 > view.height:
        return None, "out_of_bounds"
    # At a large tile offset, a genuinely subpixel width can round up to a full pixel.
    scale_x = Fraction(view.source_width, view.width)
    scale_y = Fraction(view.source_height, view.height)
    if (x2 - x1) * scale_x < _MIN_SIDE or (y2 - y1) * scale_y < _MIN_SIDE:
        return None, "degenerate"
    if view.mirrored:
        x1, x2 = view.width - x2, view.width - x1
    box = (
        float(view.origin_x + x1 * scale_x),
        float(view.origin_y + y1 * scale_y),
        float(view.origin_x + x2 * scale_x),
        float(view.origin_y + y2 * scale_y),
    )
    # Stored float coordinates must also satisfy the replay geometry contract.
    if box[2] - box[0] < _MIN_SIDE or box[3] - box[1] < _MIN_SIDE:
        return None, "degenerate"
    return box, ""


def _objects(
    rows: JsonValue, view: SentImage, lookup: dict[str, str], space: CoordinateSpace
) -> tuple[list[Detection], list[tuple[str, str]]]:
    detections: list[Detection] = []
    drops: list[tuple[str, str]] = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            drops.append(("malformed", "object is not a JSON object"))
            continue
        label = _label(row.get("label"), lookup)
        coordinates = _coordinates(_box_value(row))
        if label is None:
            drops.append(("unknown_label", str(row.get("label"))[:100]))
            continue
        if coordinates is None:
            drops.append(("malformed", "box is not four finite numbers"))
            continue
        box, reason = source_box(coordinates, view, space)
        if box is None:
            drops.append((reason, json.dumps(list(coordinates))))
            continue
        detections.append(Detection(label, box, _probability(row.get("confidence"))))
    return detections, drops


def parse_reply(
    text: str,
    view: SentImage,
    lookup: dict[str, str],
    space: CoordinateSpace,
    required: frozenset[str] = frozenset(),
) -> ParsedReply | None:
    """Return parsed content, or ``None`` when the reply holds no usable JSON document."""
    document = _document(text)
    salvaged: list[tuple[str, str]] = []
    if document is None:
        rows = _salvage(text)
        if not rows:
            return None
        document = {"objects": rows}
        salvaged.append(("malformed", f"reply was not one JSON document; kept {len(rows)} objects"))
    if not view.mirrored:
        if "box" in required and not isinstance(document.get("objects"), list):
            return None
        if (
            "classification" in required
            and view.scale == "whole"
            and not isinstance(document.get("labels"), list)
        ):
            return None
    detections, drops = _objects(document.get("objects"), view, lookup, space)
    drops = salvaged + drops
    labels: tuple[str, ...] | None = None
    raw_labels = document.get("labels")
    if isinstance(raw_labels, list):
        known = [_label(item, lookup) for item in raw_labels]
        drops.extend(
            ("unknown_label", str(item)[:100])
            for item, value in zip(raw_labels, known, strict=True)
            if value is None
        )
        labels = tuple(dict.fromkeys(value for value in known if value is not None))
    return ParsedReply(
        tuple(detections), labels, _probability(document.get("labels_confidence")), tuple(drops)
    )
