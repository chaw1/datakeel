# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Reproduce fresh-process LeRobot CLI wall time and peak RSS on fixed neutral exports."""

import hashlib
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

_ROWS_PER_SHARD = 10_000
_MEASURE_CLI = """
import resource
import sys
from datakeel.cli import main

main()
sys.stderr.write(f"episode_peak_rss={resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}\\n")
"""


def _episode(i: int) -> dict[str, object]:
    track = {
        "track_id": "cam",
        "source_id": "recording",
        "clock_domain": "device",
        "clock_kind": "capture",
        "start_tick": str(i),
        "end_tick": str(i + 1),
        "ticks_per_second": "30",
    }
    return {"episode_id": str(i), "split": "train" if i % 2 == 0 else "test", "tracks": [track]}


def _generate(directory: Path, count: int) -> str:
    directory.mkdir()
    refs: list[dict[str, str]] = []
    identity = {"dataset_id": "bench", "source_version": "generated-v1"}
    for offset in range(0, count, _ROWS_PER_SHARD):
        rows = [_episode(i) for i in range(offset, offset + _ROWS_PER_SHARD)]
        shard = {"schema_version": "episode-shard-v1", **identity, "episodes": rows}
        name = f"part-{offset // _ROWS_PER_SHARD}.json"
        raw = json.dumps(shard, separators=(",", ":")).encode()
        (directory / name).write_bytes(raw)
        refs.append({"path": name, "sha256": hashlib.sha256(raw).hexdigest()})
    index = {"schema_version": "episode-index-v1", **identity, "shards": refs}
    raw = json.dumps(index, separators=(",", ":")).encode()
    (directory / "index.json").write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def _measure(directory: Path, count: int) -> float:
    digest = _generate(directory, count)
    command = [
        sys.executable,
        "-c",
        _MEASURE_CLI,
        "audit",
        str(directory),
        "--format",
        "lerobot",
        "--episode-sidecar",
        "index.json",
        "--fail-on-leakage",
        "--json",
    ]
    start = time.perf_counter()
    result = subprocess.run(command, capture_output=True, check=False, text=True)  # noqa: S603
    elapsed = time.perf_counter() - start
    assert result.returncode == 0, result.stderr or result.stdout
    report = json.loads(result.stdout)
    assert report["episode_count"] == report["comparable_tracks"] == count
    assert report["splits"] == {"train": count // 2, "test": count // 2}
    assert report["overlap_count"] == 0
    assert report["adjacent_count"] == count - 1
    assert report["coverage_complete"]
    assert report["witnesses_truncated"]
    assert report["gate_failures"] == []
    assert len(report["witness_document"]["witnesses"]) == 256
    peak = int(result.stderr.split("episode_peak_rss=")[-1])
    rss = peak if sys.platform == "darwin" else peak * 1024
    assert rss > 0
    sys.stdout.write(
        f"{count} episodes: {elapsed:.3f}s wall, {rss / 2**20:.2f} MiB peak RSS, "
        f"index sha256 {digest}\n"
    )
    return elapsed


def test_full_cli_doubling_from_50000_to_100000(tmp_path: Path) -> None:
    """Measure complete CLI ingestion, decision, bounded witnesses and JSON output."""
    sys.stdout.write(
        f"{platform.platform()}, {platform.machine()}, Python {platform.python_version()}\n"
    )
    smaller = _measure(tmp_path / "small", 50_000)
    larger = _measure(tmp_path / "large", 100_000)
    sys.stdout.write(f"Doubling wall ratio: {larger / smaller:.2f}x\n")
