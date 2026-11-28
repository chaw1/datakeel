# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Normalize the pinned v2.1 and v3.0 directory layouts into typed episode coordinates."""

from __future__ import annotations

import importlib.util
import io
from dataclasses import dataclass
from itertools import groupby
from typing import TYPE_CHECKING

from datakeel.core.episode_models import Episode, EpisodeDataset, EpisodeTrack
from datakeel.core.errors import ValidationError
from datakeel.delivery.audit_paths import open_source
from datakeel.delivery.episode_native_info import (
    EpisodeListing,
    IndexDigest,
    NativeInfo,
    task_labels,
)
from datakeel.delivery.episode_parquet import NumericReader
from datakeel.delivery.episode_paths import (
    check_reference,
    episode_root,
    index_shards,
    read_document,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from pathlib import Path

_VIDEO_FIELDS = ("chunk_index", "file_index", "from_timestamp", "to_timestamp")
_INDEX = (
    "episode_index",
    "length",
    "dataset_from_index",
    "dataset_to_index",
    "data/chunk_index",
    "data/file_index",
)
_FRAME = ("index", "episode_index", "frame_index", "task_index")


@dataclass(frozen=True, slots=True)
class _Span:
    index: int
    length: int
    start: int
    data: str
    tracks: tuple[EpisodeTrack, ...]
    tasks: frozenset[int] | None = None


def _metadata(root: Path, name: str, digest: IndexDigest) -> bytes:
    data = read_document(root, name)
    digest.add(name, data)
    return data


def _logical(camera: str, media: str | None, length: int, fps: int) -> EpisodeTrack:
    return EpisodeTrack(
        track_id=camera,
        source_id=media,
        clock_kind="logical",
        clock_domain="episode-local-frame",
        start_tick="0",
        end_tick=str(length),
        ticks_per_second=str(fps),
    )


def _v21(root: Path, info: NativeInfo, digest: IndexDigest) -> list[_Span]:
    raw = _metadata(root, "meta/episodes.jsonl", digest)
    tasks = task_labels(_metadata(root, "meta/tasks.jsonl", digest), info.total_tasks)
    labels = {name: i for i, name in enumerate(tasks)}
    records: dict[int, EpisodeListing] = {}
    for line in io.BytesIO(raw):
        row = EpisodeListing.from_line(line)
        if row.episode_index >= info.total_episodes or row.episode_index in records:
            msg = "Invalid or duplicate LeRobot episode identity"
            raise ValidationError(msg)
        records[row.episode_index] = row
    spans: list[_Span] = []
    start = 0
    for index, row in sorted(records.items()):
        if not set(row.tasks).issubset(labels):
            msg = "Unknown task label in LeRobot episode"
            raise ValidationError(msg)
        coords = {"episode_chunk": index // info.chunks_size, "episode_index": index}
        data = info.data_path.format(**coords)
        check_reference(root, data)
        tracks: list[EpisodeTrack] = []
        for camera in info.cameras:
            media = str(info.video_path).format(video_key=camera, **coords)
            check_reference(root, media)
            tracks.append(_logical(camera, media, row.length, info.fps))
        spans.append(
            _Span(
                index,
                row.length,
                start,
                data,
                tuple(tracks),
                frozenset(labels[t] for t in row.tasks),
            )
        )
        start += row.length
    return spans


def _integer(value: float) -> int:
    if type(value) is not int or value < 0:
        msg = "LeRobot index must have nonnegative integer type"
        raise ValidationError(msg)
    return value


def _video(camera: str, values: tuple[int | float, ...], info: NativeInfo) -> EpisodeTrack:
    chunk, file, start, end = values
    media = str(info.video_path).format(
        video_key=camera, chunk_index=_integer(chunk), file_index=_integer(file)
    )
    if not 0 <= start < end:
        msg = "Invalid LeRobot container interval"
        raise ValidationError(msg)
    low, ld = start.as_integer_ratio()
    high, hd = end.as_integer_ratio()
    # Binary IEEE denominators are powers of two. Preserve the stored endpoints exactly.
    denominator = max(ld, hd)
    return EpisodeTrack(
        track_id=camera,
        source_id=media,
        clock_kind="container",
        clock_domain="container-pts",
        start_tick=str(low * (denominator // ld)),
        end_tick=str(high * (denominator // hd)),
        ticks_per_second=str(denominator),
    )


def _v3(root: Path, info: NativeInfo, digest: IndexDigest, reader: NumericReader) -> list[_Span]:
    names = _INDEX + tuple(f"videos/{key}/{col}" for key in info.cameras for col in _VIDEO_FIELDS)
    result: list[_Span] = []
    media_paths: set[str] = set()
    for shard in index_shards(root):
        source = io.BytesIO(_metadata(root, shard, digest))
        for row in reader.rows(source, names, info.total_episodes - len(result)):
            index, length, start, end, chunk, file = map(_integer, row[: len(_INDEX)])
            if end - start != length or not length or end > info.total_frames:
                msg = "LeRobot dataset_from/to_index and length disagree or exceed file bounds"
                raise ValidationError(msg)
            data = info.data_path.format(chunk_index=chunk, file_index=file)
            fields = iter(row[len(_INDEX) :])
            tracks = tuple(
                _video(key, tuple(next(fields) for _ in _VIDEO_FIELDS), info)
                for key in info.cameras
            )
            media_paths.update(track.source_id for track in tracks if track.source_id is not None)
            result.append(_Span(index, length, start, data, tracks))
    for path in sorted(media_paths):
        check_reference(root, path)
    return result


def _validate_spans(spans: list[_Span], info: NativeInfo) -> None:
    if {s.index for s in spans} != set(range(info.total_episodes)) or len(
        spans
    ) != info.total_episodes:
        msg = "LeRobot episode identities must be unique and cover total_episodes"
        raise ValidationError(msg)
    spans.sort(key=lambda s: s.start)
    previous = 0
    shards: set[str] = set()
    for path, members in groupby(spans, key=lambda s: s.data):
        if path in shards:
            msg = "LeRobot data shard has discontinuous global row ranges"
            raise ValidationError(msg)
        shards.add(path)
        for span in members:
            if span.start != previous:
                msg = "LeRobot global data intervals overlap or leave a gap"
                raise ValidationError(msg)
            previous += span.length
    if previous != info.total_frames:
        msg = "LeRobot frame count disagrees with total_frames"
        raise ValidationError(msg)


def _consume(
    rows: Iterator[tuple[int | float, ...]],
    span: _Span,
    info: NativeInfo,
) -> int | None:
    missing = 0
    for frame in range(span.length):
        row = next(rows, ())
        if not row:
            msg = "LeRobot episode extends beyond data file bounds"
            raise ValidationError(msg)
        index, episode, ordinal, task = map(_integer, row[: len(_FRAME)])
        if (index, episode, ordinal) != (span.start + frame, span.index, frame):
            msg = "LeRobot data index, episode identity or frame order mismatch"
            raise ValidationError(msg)
        if task >= info.total_tasks or (span.tasks is not None and task not in span.tasks):
            msg = "LeRobot frame references a task outside its episode"
            raise ValidationError(msg)
        if info.action:
            missing += int(row[-1])
    return missing if info.action else None


def _missing(
    root: Path,
    spans: Iterable[_Span],
    info: NativeInfo,
    reader: NumericReader,
) -> dict[int, int | None]:
    result: dict[int, int | None] = {}
    fields = (*_FRAME, "action") if info.action else _FRAME
    for data, members in groupby(spans, key=lambda s: s.data):
        group = list(members)
        with open_source(root, data) as stream:
            rows = reader.rows(stream, fields, sum(s.length for s in group))
            for span in group:
                result[span.index] = _consume(rows, span, info)
            if next(rows, None) is not None:
                msg = "LeRobot data rows outside declared episode ranges"
                raise ValidationError(msg)
    return result


def read_native(root: Path) -> EpisodeDataset:
    """Read one pinned native layout with declared identity, file and frame bounds."""
    root = episode_root(root)
    digest = IndexDigest()
    info = NativeInfo.from_document(_metadata(root, "meta/info.json", digest))
    splits = info.split_names()
    reader: NumericReader | None = None
    if info.codebase_version == "v3.0":
        reader = NumericReader()
        spans = _v3(root, info, digest, reader)
    else:
        spans = _v21(root, info, digest)
        if importlib.util.find_spec("pyarrow") is not None:
            reader = NumericReader()
    _validate_spans(spans, info)
    missing = _missing(root, spans, info, reader) if reader is not None else {}
    precision = (
        "Stored binary container seconds are mapped exactly to rational ticks without rounding. "
        "Review original clock and encoder precision at close boundaries."
        if info.codebase_version == "v3.0"
        else "Logical frame ticks at declared FPS."
    )
    if reader is None:
        precision += " PyArrow unavailable: data frame order, row bounds and actions unverified."
    return EpisodeDataset(
        dataset_id=root.name or "local",
        source_version=digest.version(),
        layout=info.codebase_version,
        fps=info.fps,
        precision=precision,
        episodes=tuple(
            Episode(
                episode_id=f"episode-{s.index}",
                split=splits[s.index],
                length=s.length,
                missing_actions=missing.get(s.index),
                tracks=s.tracks or (_logical("frames", None, s.length, info.fps),),
            )
            for s in sorted(spans, key=lambda s: s.index)
        ),
    )
