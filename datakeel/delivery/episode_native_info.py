# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Parse the pinned native metadata templates and their explicit split declarations."""

import hashlib
import io
import json
import re
from typing import Annotated, Literal, Self, cast

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, model_validator

from datakeel.core.episode_models import MAX_EPISODES, MAX_TRACKS
from datakeel.core.errors import ValidationError
from datakeel.delivery.episode_parquet import MAX_FRAMES

_V21_DATA = "data/chunk-{episode_chunk:03d}/episode_{episode_index:06d}.parquet"
_V21_VIDEO = "videos/chunk-{episode_chunk:03d}/{video_key}/episode_{episode_index:06d}.mp4"
_V3_DATA = "data/chunk-{chunk_index:03d}/file-{file_index:03d}.parquet"
_V3_VIDEO = "videos/{video_key}/chunk-{chunk_index:03d}/file-{file_index:03d}.mp4"
MAX_INDEX_BYTES = 256 * 2**20


class IndexDigest:
    """Bind local versions to named native metadata documents, with length framing."""

    def __init__(self) -> None:
        """Start a dataset-wide metadata budget."""
        self._hash = hashlib.sha256()
        self._remaining = MAX_INDEX_BYTES

    def add(self, name: str, data: bytes) -> None:
        """Commit the exact metadata bytes and canonical path."""
        self._remaining -= len(data)
        if self._remaining < 0:
            msg = "LeRobot cumulative metadata exceeds 256 MiB"
            raise ValidationError(msg)
        self._hash.update(name.encode() + b"\0" + len(data).to_bytes(8) + data)

    def version(self) -> str:
        """Return the local metadata revision."""
        return "sha256:" + self._hash.hexdigest()


def _unique(items: list[tuple[str, object]]) -> dict[str, object]:
    value = dict(items)
    if len(value) != len(items):
        msg = "Duplicate LeRobot JSON key"
        raise ValidationError(msg)
    return value


def _object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        msg = "Expected a LeRobot metadata object"
        raise ValidationError(msg)
    return cast("dict[str, object]", value)


def _json_object(data: bytes) -> dict[str, object]:
    """Decode one native JSON object, rejecting duplicate keys and excessive nesting."""
    try:
        return _object(json.loads(data.decode("utf-8"), object_pairs_hook=_unique))
    except RecursionError as exc:
        msg = "LeRobot JSON exceeds nesting limit"
        raise ValidationError(msg) from exc


class NativeInfo(BaseModel):
    """Validated fields projected from upstream info.json, which also carries feature schemas."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    codebase_version: Literal["v2.1", "v3.0"]
    total_episodes: Annotated[int, Field(gt=0, le=MAX_EPISODES)]
    total_frames: Annotated[int, Field(gt=0, le=MAX_FRAMES)]
    total_tasks: PositiveInt
    chunks_size: PositiveInt
    fps: PositiveInt
    splits: tuple[tuple[str, str], ...]
    data_path: str
    video_path: str | None = None
    cameras: Annotated[tuple[str, ...], Field(max_length=MAX_TRACKS)]
    action: bool

    @model_validator(mode="after")
    def pinned_paths(self) -> Self:
        """Refuse unfamiliar templates before formatting any paths."""
        data, video = (
            (_V21_DATA, _V21_VIDEO) if self.codebase_version == "v2.1" else (_V3_DATA, _V3_VIDEO)
        )
        if self.data_path != data or (
            self.video_path != video and (self.cameras or self.video_path is not None)
        ):
            msg = "Unsupported LeRobot data_path or video_path layout"
            raise ValidationError(msg)
        return self

    @classmethod
    def from_document(cls, data: bytes) -> Self:
        """Select only W7 fields from the native extensible metadata."""
        raw = _json_object(data)
        if raw.get("codebase_version") not in ("v2.1", "v3.0"):
            msg = "Unsupported LeRobot codebase_version (expected v2.1 or v3.0)"
            raise ValidationError(msg)
        features = _object(raw.get("features"))
        cameras = sorted(
            key for key, item in features.items() if _object(item).get("dtype") == "video"
        )
        if any(not re.fullmatch(r"[\w.-]{1,128}", key) or key in {".", ".."} for key in cameras):
            msg = "Unsafe LeRobot camera key"
            raise ValidationError(msg)
        fields = {k: raw[k] for k in cls.model_fields if k in raw}
        fields.update(
            splits=tuple(_object(raw.get("splits")).items()),
            cameras=tuple(cameras),
            action="action" in features,
        )
        return cls.model_validate(fields)

    def split_names(self) -> tuple[str | None, ...]:
        """Expand disjoint episode-index ranges with a bounded total size."""
        ranges: list[tuple[int, int, str]] = []
        for name, span in self.splits:
            if not re.fullmatch(r"[0-9]+:[0-9]+", span) or not name.strip():
                msg = "Invalid LeRobot split name or range"
                raise ValidationError(msg)
            start, end = map(int, span.split(":"))
            if not 0 <= start < end <= self.total_episodes:
                msg = "LeRobot split outside episode bounds"
                raise ValidationError(msg)
            ranges.append((start, end, name))
        result: list[str | None] = [None] * self.total_episodes
        previous = 0
        for start, end, name in sorted(ranges):
            if start < previous:
                msg = "LeRobot episode belongs to multiple splits"
                raise ValidationError(msg)
            result[start:end] = [name] * (end - start)
            previous = end
        return tuple(result)


class EpisodeListing(BaseModel):
    """Projected identity, task labels and length of a v2.1 episode JSONL entry."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    episode_index: Annotated[int, Field(ge=0, lt=MAX_EPISODES)]
    length: Annotated[int, Field(gt=0, le=MAX_FRAMES)]
    tasks: tuple[str, ...]

    @classmethod
    def from_line(cls, line: bytes) -> Self:
        """Validate required JSON types while allowing unrelated upstream fields."""
        raw = _json_object(line)
        tasks: object = raw.get("tasks")
        if not isinstance(tasks, list) or not tasks:
            msg = "LeRobot episode must list task labels"
            raise ValidationError(msg)
        return cls.model_validate(
            {
                "episode_index": raw.get("episode_index"),
                "length": raw.get("length"),
                "tasks": tuple(cast("list[object]", tasks)),
            }
        )


def task_labels(data: bytes, count: int) -> tuple[str, ...]:
    """Validate the v2.1 task dictionary used by both frame and episode indices."""
    result: dict[int, str] = {}
    for line in io.BytesIO(data):
        raw = _json_object(line)
        index, label = raw.get("task_index"), raw.get("task")
        if (
            type(index) is not int
            or not 0 <= index < count
            or index in result
            or not isinstance(label, str)
            or not label.strip()
        ):
            msg = "Invalid LeRobot task index or label"
            raise ValidationError(msg)
        result[index] = label
    if len(result) != count or len(set(result.values())) != count:
        msg = "LeRobot task labels or count disagree with info.json"
        raise ValidationError(msg)
    return tuple(result[i] for i in range(count))
