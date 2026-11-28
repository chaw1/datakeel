# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

# Typed interface of the optional comparison and training fingerprint extension.

from collections.abc import Sequence
from typing import Literal

__version__: str

def compare(
    hashes: Sequence[int],
    threshold: int = 8,
    prefix_bits: int = 4,
    mode: Literal["prefix", "exact"] = "prefix",
) -> list[tuple[int, int, int]]: ...
def compare_cross(
    hashes: Sequence[int], partitions: Sequence[int], threshold: int = 8
) -> list[tuple[int, int, int]]: ...
def training_fingerprint(text: str) -> tuple[int, bytes]: ...
def training_shingles(text: str) -> bytes: ...
def training_dice(left: bytes, right: bytes) -> float: ...
