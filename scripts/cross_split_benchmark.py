# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Measure deterministic cross-split kernels against Python and the former native report path."""

from __future__ import annotations

import argparse
import hashlib
import platform
import struct
from pathlib import Path
from random import Random
from statistics import median
from time import perf_counter
from typing import TYPE_CHECKING

from rich.console import Console

from datakeel.core.models import BoundaryModel
from datakeel.operators.evidence.near_duplicate_hashes import (
    HashPair,
    compare_cross_hashes,
    compare_hashes,
)

if TYPE_CHECKING:
    from collections.abc import Callable

SEED = 20261128


class Workload(BoundaryModel):
    """Carry generated unsigned hashes and non-secret synthetic partition labels."""

    name: str
    hashes: tuple[int, ...]
    partitions: tuple[int, ...]


class Measurement(BoundaryModel):
    """Record median call time including validation and result conversion, excluding imports."""

    implementation: str
    seconds: float
    pair_count: int
    pair_digest: str


class BenchmarkCase(BoundaryModel):
    """Bind comparable calls to one fixed input and its digest."""

    name: str
    size: int
    repeats: int
    input_digest: str
    measurements: tuple[Measurement, ...]
    rust_speedup_over_python: float
    rust_speedup_over_previous: float


class BenchmarkReport(BoundaryModel):
    """Retain the environment and every parity-checked generated workload."""

    seed: int = SEED
    python: str
    platform: str
    cases: tuple[BenchmarkCase, ...]


def workloads(size: int) -> tuple[Workload, ...]:
    """Exercise random planted cross-prefix matches, skewed repeats and a single split."""
    if size < 100:  # noqa: PLR2004  # Ensure a nonempty held-out partition and planted pairs.
        msg = "Benchmark size must be at least 100"
        raise ValueError(msg)
    rng = Random(SEED)  # noqa: S311  # Public reproducible synthetic fixtures.
    hashes = [rng.getrandbits(64) for _ in range(size)]
    partitions = [0 if index < size * 99 // 100 else 1 for index in range(size)]
    for index in range(size // 100):
        hashes[-index - 1] = hashes[index] ^ (1 << (63 - index % 64))
    return (
        Workload(name="random-planted", hashes=tuple(hashes), partitions=tuple(partitions)),
        Workload(name="repeated-skewed", hashes=(0,) * size, partitions=tuple(partitions)),
        Workload(name="single-split", hashes=(0,) * size, partitions=(0,) * size),
    )


def _digest(values: tuple[HashPair, ...]) -> str:
    digest = hashlib.sha256()
    for pair in values:
        digest.update(struct.pack("<QQQ", *pair))
    return digest.hexdigest()


def _measure(
    implementation: str, operation: Callable[[], tuple[HashPair, ...]], repeats: int
) -> Measurement:
    timings: list[float] = []
    digest = ""
    pairs: tuple[HashPair, ...] = ()
    for _ in range(repeats):
        start = perf_counter()
        pairs = operation()
        timings.append(perf_counter() - start)
        current = _digest(pairs)
        if digest and digest != current:
            msg = "Comparison results changed between repetitions"
            raise RuntimeError(msg)
        digest = current
    return Measurement(
        implementation=implementation,
        seconds=median(timings),
        pair_count=len(pairs),
        pair_digest=digest,
    )


def measure_case(workload: Workload, repeats: int = 3) -> BenchmarkCase:
    """Fail closed on any Python/native/previous-path pair difference before reporting speed."""
    if repeats < 1:
        msg = "Benchmark repeats must be positive"
        raise ValueError(msg)

    def previous() -> tuple[HashPair, ...]:
        pairs = compare_hashes(workload.hashes, mode="exact", accel="required").pairs
        return tuple(
            pair for pair in pairs if workload.partitions[pair[0]] != workload.partitions[pair[1]]
        )

    python = _measure(
        "python",
        lambda: compare_cross_hashes(workload.hashes, workload.partitions, accel="off").pairs,
        repeats,
    )
    rust = _measure(
        "rust",
        lambda: compare_cross_hashes(workload.hashes, workload.partitions, accel="required").pairs,
        repeats,
    )
    old = _measure("previous-rust-filter", previous, repeats)
    measurements = (python, rust, old)
    if len({result.pair_digest for result in measurements}) != 1:
        msg = f"Backend parity failed for {workload.name}"
        raise RuntimeError(msg)
    return BenchmarkCase(
        name=workload.name,
        size=len(workload.hashes),
        repeats=repeats,
        input_digest=hashlib.sha256(workload.model_dump_json().encode()).hexdigest(),
        measurements=measurements,
        rust_speedup_over_python=python.seconds / rust.seconds,
        rust_speedup_over_previous=old.seconds / rust.seconds,
    )


def main() -> None:
    """Write local evidence without changing dependencies, fixtures or gate thresholds."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", type=int, default=1500)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path, default=Path("artifacts/cross-split-benchmark.json"))
    args = parser.parse_args()
    report = BenchmarkReport(
        python=platform.python_version(),
        platform=platform.platform(),
        cases=tuple(measure_case(workload, args.repeats) for workload in workloads(args.size)),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    for case in report.cases:
        Console().print(
            f"{case.name}: {case.rust_speedup_over_python:.2f}x Python, "
            f"{case.rust_speedup_over_previous:.2f}x previous native report path"
        )


if __name__ == "__main__":
    main()
