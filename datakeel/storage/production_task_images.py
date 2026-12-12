# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Resolve version-pinned task images through the object store for server-side model work."""

from functools import lru_cache

from PIL import Image

from datakeel.operators.evidence.image_phash import dhash
from datakeel.storage.objects import object_store
from datakeel.storage.workbench_pixels import workbench_image


def sample_image(key: str) -> Image.Image:
    """Open the workbench pixels of one stored sample."""
    return workbench_image(object_store().materialize(key))


@lru_cache(maxsize=20000)
def sample_hash(key: str) -> int | None:
    """Cache the 64-bit dHash of immutable stored content; undecodable images have none."""
    try:
        with sample_image(key) as image:
            return int(dhash(image), 16)
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
