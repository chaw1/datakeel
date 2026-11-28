# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Benchmark evidence is deterministic and rejects a backend mismatch before claiming speed."""

from collections.abc import Sequence

import pytest

from datakeel.operators.evidence.near_duplicate_hashes import AccelMode, HashComparison
from scripts import cross_split_benchmark


def test_generated_benchmarks_preserve_planted_pairs_and_all_backend_digests() -> None:
    """A small real release-extension run checks every reported performance comparison."""
    workloads = cross_split_benchmark.workloads(100)
    assert workloads == cross_split_benchmark.workloads(100)
    cases = [cross_split_benchmark.measure_case(workload, 1) for workload in workloads]
    assert [case.measurements[0].pair_count for case in cases] == [1, 99, 0]
    assert all(len({m.pair_digest for m in case.measurements}) == 1 for case in cases)
    assert all(m.seconds > 0 for case in cases for m in case.measurements)


def test_backend_parity_failure_prevents_speed_report(monkeypatch: pytest.MonkeyPatch) -> None:
    """An intentionally wrong Python pair must make the benchmark fail closed."""
    original = cross_split_benchmark.compare_cross_hashes

    def broken(
        hashes: Sequence[int], partitions: Sequence[int], *, accel: AccelMode
    ) -> HashComparison:
        result = original(hashes, partitions, accel=accel)
        return result.model_copy(update={"pairs": ((0, 1, 0),)}) if accel == "off" else result

    monkeypatch.setattr(cross_split_benchmark, "compare_cross_hashes", broken)
    with pytest.raises(RuntimeError, match="Backend parity failed"):
        cross_split_benchmark.measure_case(cross_split_benchmark.workloads(100)[1], 1)


def test_invalid_benchmark_sizes_and_repeats_fail_explicitly() -> None:
    """Empty timing samples or workloads cannot produce invented speedup evidence."""
    with pytest.raises(ValueError, match="at least 100"):
        cross_split_benchmark.workloads(99)
    with pytest.raises(ValueError, match="positive"):
        cross_split_benchmark.measure_case(cross_split_benchmark.workloads(100)[0], 0)
