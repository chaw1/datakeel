# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Export only the selected raw review crops, with no prediction or strategy overlays."""

from __future__ import annotations

import math
import os
from hashlib import sha256
from io import BytesIO
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING

from PIL import Image
from rich.console import Console

from datakeel.annotation_qa.hard_examples import select_hard_examples
from datakeel.cli.blind_reviews import blind_template
from datakeel.cli.hard_examples import read_selection
from datakeel.cli.production_regions import read_regions
from datakeel.cli.region_review_html import render_review
from datakeel.core.errors import ValidationError
from datakeel.core.models import BoundaryModel

if TYPE_CHECKING:
    from pathlib import Path

    from datakeel.core.hard_example_models import HardExampleRow, RegionBox
    from datakeel.storage.database import Database

_MAX_JPEG_BYTES = 32 * 1024 * 1024


class ReviewPackReceipt(BoundaryModel):
    """Bind a locally published file to the exact selection used by offline scoring."""

    selection_digest: str
    regions: int
    sha256: str
    size: int


def _thumbnail(image: Image.Image, box: RegionBox) -> bytes:
    # Already validated against the same original while encoding this region.
    left, top, right, bottom = box
    bounds = (math.floor(left), math.floor(top), math.ceil(right), math.ceil(bottom))
    with image.crop(bounds) as crop, BytesIO() as output:
        crop.info.clear()
        crop.thumbnail((768, 768), Image.Resampling.LANCZOS)
        crop.save(output, format="JPEG", quality=90, subsampling=0)
        return output.getvalue()


def _publish(output: Path, document: bytes) -> None:
    # Link a complete private file, atomically refusing both existing paths and symlinks.
    with NamedTemporaryFile(dir=output.parent, delete_on_close=False) as stage:
        stage.write(document)
        stage.close()
        os.link(stage.name, output)


def write_review_pack(
    db: Database, plan: Path, selection: Path, output: Path, actor: str
) -> ReviewPackReceipt:
    """Reauthorize every input, reproduce the ranking, then release the blind union once."""
    try:
        if output.suffix.lower() != ".html":
            message = "review_output_requires_html"
            raise ValidationError(message)
        frozen = read_selection(selection)
        template, region_ids = blind_template(frozen)
        wanted = set(region_ids)
        images: dict[str, bytes] = {}
        total = 0

        def collect(image: Image.Image, rows: tuple[HardExampleRow, ...]) -> None:
            nonlocal total
            for row in rows:
                if row.region_id in wanted and row.origin is not None:
                    jpeg = _thumbnail(image, row.origin.box)
                    total += len(jpeg)
                    if total > _MAX_JPEG_BYTES:
                        message = "review_pack_image_limit"
                        raise ValidationError(message)
                    images[row.region_id] = jpeg

        request = read_regions(db, plan, actor, consume=collect)
        if select_hard_examples(request) != frozen or images.keys() != wanted:
            message = "review_selection_mismatch"
            raise ValidationError(message)
        ordered = tuple(images[key] for key in region_ids)
        document = render_review(template, ordered).encode("utf-8")
        _publish(output, document)
    except (OSError, ValueError) as error:
        reason = str(error) if isinstance(error, ValidationError) else type(error).__name__
        Console(stderr=True).file.write(f"Could not export review pack. {reason}\n")
        raise SystemExit(2) from None
    return ReviewPackReceipt(
        selection_digest=frozen.selection_digest,
        regions=len(ordered),
        sha256=sha256(document).hexdigest(),
        size=len(document),
    )
