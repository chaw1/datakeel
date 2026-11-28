# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Cross-partition search agrees with independent brute force and optional backend policy."""

from itertools import combinations
from random import Random
from types import SimpleNamespace
from typing import NoReturn, cast

import datakeel_accel
import pytest

from datakeel.core.errors import ExecutionError, ValidationError
from datakeel.operators.evidence import near_duplicate_hashes
from datakeel.operators.evidence.near_duplicate_hashes import (
    compare_cross_hashes,
    compare_cross_python,
    compare_python,
)


@pytest.mark.parametrize("threshold", range(65))
@pytest.mark.parametrize("pattern", ["random", "repeated", "one-split"])
def test_cross_search_matches_brute_force_for_every_threshold(threshold: int, pattern: str) -> None:
    """Keep original indices, inclusive distances and unique pairs across arbitrary labels."""
    rng = Random(threshold)  # noqa: S311  # Reproducible synthetic hashes.
    hashes = [rng.getrandbits(64) for _ in range(24)]
    if pattern == "repeated":
        hashes = [value & 255 for value in hashes]
    hashes.extend([0, 1 << 63, (1 << 64) - 1, hashes[0], hashes[0] ^ 255])
    partitions = [((1 << 64) - 1, 0, 71)[i % 3] for i in range(len(hashes))]
    if pattern == "one-split":
        partitions = [71] * len(hashes)
    expected = [
        (left, right, distance)
        for (left, a), (right, b) in combinations(enumerate(hashes), 2)
        if partitions[left] != partitions[right] and (distance := (a ^ b).bit_count()) <= threshold
    ]
    assert compare_cross_python(hashes, partitions, threshold) == expected
    assert datakeel_accel.compare_cross(hashes, partitions, threshold) == expected
    assert expected == [
        pair
        for pair in compare_python(hashes, threshold, mode="exact")
        if partitions[pair[0]] != partitions[pair[1]]
    ]
    assert expected == sorted(set(expected))


@pytest.mark.parametrize(("hashes", "partitions"), [([], []), ([7], [0]), ([7, 7], [3, 3])])
def test_empty_and_single_partition_inputs_are_empty(
    hashes: list[int], partitions: list[int]
) -> None:
    """A partition without a peer never materializes any within-split pairs."""
    assert datakeel_accel.compare_cross(hashes, partitions) == []
    assert compare_cross_python(hashes, partitions) == []


def test_native_tuple_inputs_and_parallel_results_preserve_input_order() -> None:
    """Repeated parallel invocations cannot reorder or transitively expand direct edges."""
    hashes = (0, 1 << 63, (1 << 63) | 255, 0)
    partitions = (2, 1, 0, 0)
    expected = [(0, 1, 1), (0, 3, 0), (1, 2, 8), (1, 3, 1)]
    for _ in range(5):
        assert datakeel_accel.compare_cross(hashes, partitions) == expected


@pytest.mark.parametrize("partitions", [[], [0], [0, 1, 2], [-1, 1], [0, 1 << 64]])
def test_partition_length_and_unsigned_boundaries_fail_before_comparison(
    partitions: list[int],
) -> None:
    """Malformed labels cannot wrap or silently truncate a batch."""
    with pytest.raises(ValidationError, match="Partitions"):
        compare_cross_hashes([0, 1], partitions, accel="off")
    with pytest.raises((ValueError, OverflowError)):
        datakeel_accel.compare_cross([0, 1], partitions)


@pytest.mark.parametrize("threshold", [-1, 65, 1 << 32])
def test_cross_threshold_outside_hash_width_is_rejected(threshold: int) -> None:
    """Even an empty batch must validate the requested distance."""
    with pytest.raises(ValidationError, match="threshold"):
        compare_cross_python([], [], threshold)
    with pytest.raises((ValueError, OverflowError)):
        datakeel_accel.compare_cross([], [], threshold)


@pytest.mark.parametrize("hashes", [[-1, 0], [1 << 64, 0]])
def test_cross_hashes_outside_u64_are_rejected(hashes: list[int]) -> None:
    """Neither implementation can silently wrap an invalid hash."""
    with pytest.raises(ValidationError, match="unsigned"):
        compare_cross_hashes(hashes, [0, 1])
    with pytest.raises(OverflowError):
        datakeel_accel.compare_cross(hashes, [0, 1])


@pytest.mark.parametrize("partitions", [[0.5, 1], ["0", 1], [None, 1]])
def test_native_rejects_non_integer_partition_labels(partitions: list[object]) -> None:
    """The integer-only interface must not coerce floats or strings."""
    with pytest.raises(TypeError):
        datakeel_accel.compare_cross([0, 1], cast("list[int]", partitions))


@pytest.mark.parametrize("missing", [True, False])
def test_auto_falls_back_and_required_explains_missing_or_old_extension(
    monkeypatch: pytest.MonkeyPatch, *, missing: bool
) -> None:
    """An installed extension that predates compare_cross is a supported auto fallback."""

    def load() -> SimpleNamespace:
        if missing:
            raise ModuleNotFoundError(name="datakeel_accel")
        return SimpleNamespace(__version__="old")

    monkeypatch.setattr(near_duplicate_hashes, "_load_accel", load)
    result = compare_cross_hashes([0, 1], [0, 1], accel="auto")
    assert result.pairs == ((0, 1, 1),)
    assert result.implementation == "python"
    with pytest.raises(ExecutionError, match=r"required.*compare_cross.*maturin"):
        compare_cross_hashes([], [], accel="required")


def test_off_environment_never_imports_native_and_required_uses_rust(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The existing prefixed setting controls the new kernel without separate configuration."""
    monkeypatch.setenv("DATAKEEL_ACCEL", "required")
    assert compare_cross_hashes([0, 1], [0, 1]).implementation == "rust"

    def unexpected() -> NoReturn:
        pytest.fail("Disabled acceleration attempted an optional import")

    monkeypatch.setattr(near_duplicate_hashes, "_load_accel", unexpected)
    monkeypatch.setenv("DATAKEEL_ACCEL", "off")
    result = compare_cross_hashes([0, 1], [0, 1])
    assert result.pairs == ((0, 1, 1),)
    assert result.implementation == "python"
