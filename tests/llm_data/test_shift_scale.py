# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Reproduce the 100k/200k audit matrix with a fresh scanner process for each size."""

from __future__ import annotations

import json
import math
import platform
import resource
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from datakeel.core.corpus_shift import ShiftConfig
from datakeel.llm_data.shift_audit import analyze_shift
from tests.llm_data.test_shift_inputs import file_sha256, manifest, shard

if TYPE_CHECKING:
    from collections.abc import Iterator


def _rows(count: int, source: str, *, candidate: bool) -> Iterator[dict[str, str]]:
    for index in range(count):
        label = ("common", "less", "rare")[index % 3]
        yield {
            "id": f"{source}-{index}",
            "instruction": f"Explain the {source} observation {index}.",
            "output": f"Measurement {index}.",
            "category": "common" if candidate and label == "rare" else label,
        }


def _corpus(directory: Path, rows: int) -> tuple[Path, Path]:
    paths: list[Path] = []
    for name in ("reference", "candidate"):
        side = directory / name
        files = [
            shard(
                side / f"{source}.jsonl",
                _rows(rows // 2, source, candidate=name == "candidate"),
                source=source,
            )
            for source in ("east", "west")
        ]
        meta = {"parent_sha256": file_sha256(paths[0])} if paths else {}
        paths.append(manifest(side / "manifest.json", files, generation=name, **meta))
    return paths[0], paths[1]


def _peak_bytes() -> int:
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return rss if sys.platform == "darwin" else rss * 1024


def _matrix() -> None:
    for rows in (100_000, 200_000):
        with TemporaryDirectory() as name:
            directory = Path(name)
            reference, candidate = _corpus(directory, rows)
            command = [
                sys.executable,
                "-m",
                "tests.llm_data.test_shift_scale",
                str(reference),
                str(candidate),
                str(rows),
            ]
            result = subprocess.run(command, capture_output=True, text=True, check=True)  # noqa: S603
            sys.stdout.write(result.stdout)


def _measure(reference: Path, candidate: Path, rows: int) -> dict[str, object]:
    config = ShiftConfig()
    baseline = _peak_bytes()
    started = time.perf_counter()
    cpu_started = time.process_time()
    report = analyze_shift(reference, candidate, config)
    seconds = time.perf_counter() - started
    cpu_seconds = time.process_time() - cpu_started
    peak = _peak_bytes()
    assert report.reference.statistics.rows == report.candidate.statistics.rows == rows
    comparison = report.global_comparison
    assert comparison.reference_documents == comparison.candidate_documents == rows
    assert comparison.reference_clusters == comparison.candidate_clusters == rows
    assert [g.comparison.reference_documents for g in report.groups if g.language is None] == [
        rows // 2
    ] * 2
    assert comparison.by_document.disappeared_categories == ("rare",)
    expected_mass = 1 - 2 * (rows // 2 // 3) / rows
    assert math.isclose(comparison.by_document.reference_retained_mass, expected_mass)
    scratch = max(report.reference.scratch_bytes, report.candidate.scratch_bytes)
    assert 0 < scratch <= config.max_scratch_bytes
    assert peak - baseline < 64 * 1024**2
    return {
        "rows_per_snapshot": rows,
        "reference_documents": comparison.reference_documents,
        "candidate_documents": comparison.candidate_documents,
        "physical_lines": 2 * rows,
        "reference_retained_mass": comparison.by_document.reference_retained_mass,
        "input_jsonl_bytes": sum(
            p.stat().st_size for p in reference.parent.parent.rglob("*.jsonl")
        ),
        "baseline_rss_bytes": baseline,
        "peak_rss_bytes": peak,
        "incremental_rss_bytes": peak - baseline,
        "peak_scratch_bytes": scratch,
        "seconds": round(seconds, 3),
        "cpu_seconds": round(cpu_seconds, 3),
        "system": platform.platform(),
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
    }


def test_scale_fixture_coverage(tmp_path: Path) -> None:
    """Exercise the benchmark oracle in the quick gate using two non-divisible strata."""
    ref, candidate = _corpus(tmp_path, 100)
    assert _measure(ref, candidate, 100)["physical_lines"] == 200


if __name__ == "__main__":
    if len(sys.argv) == 1:
        _matrix()
    else:
        metrics = _measure(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]))
        sys.stdout.write(json.dumps(metrics) + "\n")
