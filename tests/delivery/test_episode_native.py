# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise pinned LeRobot layouts using generated local numeric shards and untouched media."""

from __future__ import annotations

import importlib
import json
import math
from fractions import Fraction
from typing import TYPE_CHECKING

import pytest

from datakeel.delivery.episode_native import read_native

if TYPE_CHECKING:
    from pathlib import Path


def _write(root: Path, name: str, data: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data)


def _parquet(path: Path, cols: dict[str, list[object]]) -> None:
    arrow = pytest.importorskip("pyarrow")
    parquet = importlib.import_module("pyarrow.parquet")
    path.parent.mkdir(parents=True, exist_ok=True)
    parquet.write_table(arrow.table(cols), path, write_page_checksum=True)


def _info(root: Path, version: str) -> None:
    data = (
        "data/chunk-{episode_chunk:03d}/episode_{episode_index:06d}.parquet"
        if version == "v2.1"
        else "data/chunk-{chunk_index:03d}/file-{file_index:03d}.parquet"
    )
    video = (
        "videos/chunk-{episode_chunk:03d}/{video_key}/episode_{episode_index:06d}.mp4"
        if version == "v2.1"
        else "videos/{video_key}/chunk-{chunk_index:03d}/file-{file_index:03d}.mp4"
    )
    info = {
        "codebase_version": version,
        "total_episodes": 2,
        "total_frames": 4,
        "chunks_size": 1000,
        "fps": 10,
        "total_tasks": 1,
        "splits": {"train": "0:1", "test": "1:2"},
        "data_path": data,
        "video_path": video,
        "features": {"observation.image": {"dtype": "video"}, "action": {"dtype": "float32"}},
    }
    _write(root, "meta/info.json", json.dumps(info))


def _frames(indices: list[int]) -> dict[str, list[object]]:
    return {
        "index": list(indices),
        "episode_index": [i // 2 for i in indices],
        "frame_index": [i % 2 for i in indices],
        "task_index": [0] * len(indices),
        "action": [[1.0, math.nan if i == 2 else 0.0] for i in indices],
        "unused": [bytes(8192)] * len(indices),
    }


def _episodes(root: Path, **columns: list[object]) -> None:
    rows: dict[str, list[object]] = {
        "episode_index": [0, 1],
        "length": [2, 2],
        "dataset_from_index": [0, 2],
        "dataset_to_index": [2, 4],
        "data/chunk_index": [0, 0],
        "data/file_index": [0, 0],
        "videos/observation.image/chunk_index": [0, 0],
        "videos/observation.image/file_index": [0, 0],
        "videos/observation.image/from_timestamp": [0.0, 16.1],
        "videos/observation.image/to_timestamp": [16.1, 27.900000000000002],
        "unused": [bytes(8192)] * 2,
    }
    _parquet(root / "meta/episodes/chunk-000/file-000.parquet", {**rows, **columns})


def write_native(root: Path, version: str) -> None:
    """Generate a local split fixture, with data and video sharing only in v3."""
    _info(root, version)
    if version == "v2.1":
        task = {"task_index": 0, "task": "Place block"}
        _write(root, "meta/tasks.jsonl", json.dumps(task))
        episodes = ({"episode_index": i, "length": 2, "tasks": ["Place block"]} for i in (1, 0))
        _write(root, "meta/episodes.jsonl", "\n".join(map(json.dumps, episodes)))
        for index in range(2):
            path = f"chunk-000/episode_{index:06d}.parquet"
            _parquet(root / "data" / path, _frames([2 * index, 2 * index + 1]))
            _write(root, f"videos/chunk-000/observation.image/episode_{index:06d}.mp4", "")
    else:
        _episodes(root)
        _write(root, "videos/observation.image/chunk-000/file-000.mp4", "")
        _parquet(root / "data/chunk-000/file-000.parquet", _frames([0, 1, 2, 3]))


@pytest.mark.parametrize("version", ["v2.1", "v3.0"])
def test_native_coordinates_retain_original_clock_semantics(tmp_path: Path, version: str) -> None:
    """Native frame clocks are logical, with v3 container intervals sharing an exact boundary."""
    write_native(tmp_path, version)
    result = read_native(tmp_path)
    first, second = result.episodes
    assert (first.split, second.split) == ("train", "test")
    assert (first.missing_actions, second.missing_actions) == (0, 1)
    assert result.source_version.startswith("sha256:")
    a, b = first.tracks[0], second.tracks[0]
    if version == "v3.0":
        assert a.clock_kind == b.clock_kind == "container"
        assert a.source_id == b.source_id == "videos/observation.image/chunk-000/file-000.mp4"
        end = Fraction(int(str(a.end_tick)), int(str(a.ticks_per_second)))
        start = Fraction(int(str(b.start_tick)), int(str(b.ticks_per_second)))
        assert end == start == Fraction(16.1)
    else:
        assert a.clock_kind == b.clock_kind == "logical"
        assert a.source_id != b.source_id
        assert a.ticks_per_second == "10"


def test_v21_without_arrow_checks_json_and_preserves_unknown_actions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Metadata-only mode retains explicit incompleteness without loading the numeric adapter."""
    _info(tmp_path, "v2.1")
    _write(tmp_path, "meta/tasks.jsonl", '{"task_index":0,"task":"Place"}')
    _write(
        tmp_path,
        "meta/episodes.jsonl",
        "\n".join(
            json.dumps({"episode_index": i, "tasks": ["Place"], "length": 2}) for i in range(2)
        ),
    )
    for i in range(2):
        _write(tmp_path, f"data/chunk-000/episode_{i:06d}.parquet", "")
        _write(tmp_path, f"videos/chunk-000/observation.image/episode_{i:06d}.mp4", "")
    monkeypatch.setattr(importlib.util, "find_spec", lambda _: None)
    result = read_native(tmp_path)
    assert result.episodes[0].missing_actions is None
    assert "unverified" in str(result.precision)


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("episode_index", [0, 0]),
        ("dataset_from_index", [0, 1]),
        ("length", [1, 2]),
        ("videos/observation.image/to_timestamp", [0.0, 12.0]),
        ("data/chunk_index", [0, -1]),
    ],
)
def test_corrupt_episode_index_fails_closed(tmp_path: Path, field: str, bad: list[object]) -> None:
    """Coordinates, range bounds, lengths and identities must agree across the index."""
    write_native(tmp_path, "v3.0")
    _episodes(tmp_path, **{field: bad})
    with pytest.raises(ValueError, match=r"LeRobot|NativeInfo"):
        read_native(tmp_path)


@pytest.mark.parametrize("column", ["index", "frame_index", "task_index", "episode_index"])
def test_frame_rows_must_match_their_episode_mapping(tmp_path: Path, column: str) -> None:
    """A valid-looking episode index cannot hide reordered or misattributed data rows."""
    write_native(tmp_path, "v3.0")
    rows = _frames([0, 1, 2, 3])
    rows[column][-1] = 9
    _parquet(tmp_path / "data/chunk-000/file-000.parquet", rows)
    with pytest.raises(ValueError, match="LeRobot"):
        read_native(tmp_path)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("codebase_version", "v2.0"),
        ("data_path", "../other"),
        ("features", {"../other": {"dtype": "video"}}),
        ("splits", {"train": "0:1", "test": "0:2"}),
        ("total_episodes", 100001),
    ],
)
def test_unknown_layout_and_invalid_info_refused(tmp_path: Path, field: str, value: object) -> None:
    """Defective headers fail before any Parquet or media access."""
    _info(tmp_path, "v3.0")
    path = tmp_path / "meta/info.json"
    info = json.loads(path.read_text())
    info[field] = value
    path.write_text(json.dumps(info))
    with pytest.raises(ValueError, match=r"LeRobot|NativeInfo"):
        read_native(tmp_path)


def test_v3_missing_reader_is_actionable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing reader guidance also works with only a native info.json at hand."""
    _info(tmp_path, "v3.0")

    def missing(_: str) -> object:
        raise ModuleNotFoundError

    monkeypatch.setattr(importlib, "import_module", missing)
    with pytest.raises(ValueError, match="pip install pyarrow"):
        read_native(tmp_path)


def test_cannot_read_outside_root_through_native_media_or_index(tmp_path: Path) -> None:
    """Referenced assets and discovered index directories both receive no-follow checks."""
    root = tmp_path / "dataset"
    write_native(root, "v3.0")
    path = root / "videos/observation.image/chunk-000/file-000.mp4"
    path.unlink()
    path.symlink_to(tmp_path / "other.mp4")
    with pytest.raises(OSError, match=r"symbolic|symlink"):
        read_native(root)
    chunk = root / "meta/episodes/chunk-000"
    outside = tmp_path / "outside"
    chunk.rename(outside)
    chunk.symlink_to(outside)
    with pytest.raises(ValueError, match="symlink"):
        read_native(root)


def test_shared_data_positions_are_global_and_each_camera_has_its_own_clock(tmp_path: Path) -> None:
    """A new file may start at global frame two, while each camera carries independent PTS."""
    write_native(tmp_path, "v3.0")
    path = tmp_path / "meta/info.json"
    info = json.loads(path.read_text())
    info["features"]["wrist"] = {"dtype": "video"}
    path.write_text(json.dumps(info))
    _episodes(
        tmp_path,
        **{
            "data/file_index": [0, 1],
            "videos/wrist/chunk_index": [0, 0],
            "videos/wrist/file_index": [0, 0],
            "videos/wrist/from_timestamp": [5.0, 6.0],
            "videos/wrist/to_timestamp": [7.0, 8.0],
        },
    )
    _write(tmp_path, "videos/wrist/chunk-000/file-000.mp4", "")
    _parquet(tmp_path / "data/chunk-000/file-000.parquet", _frames([0, 1]))
    _parquet(tmp_path / "data/chunk-000/file-001.parquet", _frames([2, 3]))
    data = read_native(tmp_path)
    assert [s.track_id for s in data.episodes[0].tracks] == ["observation.image", "wrist"]
    assert data.episodes[0].tracks[1].end_tick == "7"
    assert data.episodes[1].tracks[1].start_tick == "6"


def test_v3_missing_or_short_data_shard_does_not_pass_metadata_check(tmp_path: Path) -> None:
    """A matching total_frames header cannot prove physical data file bounds."""
    write_native(tmp_path, "v3.0")
    path = tmp_path / "data/chunk-000/file-000.parquet"
    _parquet(path, _frames([0, 1, 2]))
    with pytest.raises(ValueError, match="file bounds"):
        read_native(tmp_path)
    path.unlink()
    with pytest.raises(FileNotFoundError):
        read_native(tmp_path)


def test_v21_task_labels_and_duplicate_json_keys_require_unambiguous_identity(
    tmp_path: Path,
) -> None:
    """Version identity includes exact task and episode declarations."""
    write_native(tmp_path, "v2.1")
    path = tmp_path / "meta/tasks.jsonl"
    path.write_text('{"task_index":0,"task_index":0,"task":"Place block"}')
    with pytest.raises(ValueError, match="Duplicate LeRobot JSON key"):
        read_native(tmp_path)
    path.write_text('{"task_index":0,"task":"different task"}')
    with pytest.raises(ValueError, match="Unknown task"):
        read_native(tmp_path)
