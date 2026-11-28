# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Read a publisher's versioned JSON index and verify each selected shard before use."""

import hashlib
import json
from pathlib import Path
from typing import Literal, Never, cast

from pydantic import Field, JsonValue

from datakeel.core.episode_models import MAX_EPISODES, Episode, EpisodeDataset, Identity
from datakeel.core.errors import ValidationError
from datakeel.core.models import BoundaryModel
from datakeel.delivery.episode_paths import episode_root, read_document

MAX_INDEX_SHARDS = 256
MAX_TOTAL_BYTES = 128 * 1024 * 1024


class _ShardRef(BoundaryModel):
    """Bind a root-relative metadata file to its exact bytes, including whitespace."""

    path: str = Field(min_length=1, max_length=4096)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$", max_length=64)


class _Index(BoundaryModel):
    """The explicitly selected local index declares one dataset revision."""

    schema_version: Literal["episode-index-v1"]
    dataset_id: Identity
    source_version: Identity
    fps: float | None = Field(default=None, gt=0, allow_inf_nan=False, strict=True)
    shards: tuple[_ShardRef, ...] = Field(min_length=1, max_length=MAX_INDEX_SHARDS, fail_fast=True)


class _Shard(BoundaryModel):
    """The repeated identity prevents accidentally joining exports from different versions."""

    schema_version: Literal["episode-shard-v1"]
    dataset_id: Identity
    source_version: Identity
    episodes: tuple[Episode, ...] = Field(min_length=1, max_length=MAX_EPISODES, fail_fast=True)


def _unique_fields(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        message = "Duplicate JSON fields in episode metadata"
        raise ValueError(message)
    return fields


def _reject_constant(_value: str) -> Never:
    message = "Episode metadata requires finite JSON numbers"
    raise ValueError(message)


def _document(raw: bytes) -> dict[str, JsonValue]:
    try:
        value = cast(
            "JsonValue",
            json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=_unique_fields,
                parse_constant=_reject_constant,
            ),
        )
    except RecursionError as error:
        message = "Episode JSON exceeds the nesting limit"
        raise ValueError(message) from error
    if not isinstance(value, dict):
        message = "Episode metadata must be a JSON object"
        raise ValidationError(message)
    return value


def _verified_episodes(
    raw: bytes, ref: _ShardRef, index: _Index, remaining: int
) -> tuple[Episode, ...]:
    if hashlib.sha256(raw).hexdigest() != ref.sha256:
        message = f"Episode shard SHA-256 mismatch: {ref.path}"
        raise ValueError(message)
    payload = _document(raw)
    if (payload.get("dataset_id"), payload.get("source_version")) != (
        index.dataset_id,
        index.source_version,
    ):
        message = f"Episode shard dataset_id/source_version differs from index: {ref.path}"
        raise ValueError(message)
    episodes = payload.get("episodes")
    if isinstance(episodes, list) and len(episodes) > remaining:
        message = f"Episode count exceeds the {MAX_EPISODES} limit"
        raise ValueError(message)
    return _Shard.model_validate(payload).episodes


def read_sidecar(root: Path, relative: str) -> EpisodeDataset:
    """Read hash-bound neutral shards in one confined local directory without opening media."""
    root = episode_root(root)
    raw = read_document(root, relative)
    total_bytes = len(raw)
    index = _Index.model_validate(_document(raw))
    paths = {ref.path for ref in index.shards}
    if len(paths) != len(index.shards) or relative in paths:
        message = "Episode shard paths must be unique and distinct from the index"
        raise ValueError(message)
    episodes: list[Episode] = []
    for ref in index.shards:
        raw = read_document(root, ref.path)
        total_bytes += len(raw)
        if total_bytes > MAX_TOTAL_BYTES:
            message = f"Episode index and shards exceed the {MAX_TOTAL_BYTES} total byte limit"
            raise ValueError(message)
        episodes.extend(_verified_episodes(raw, ref, index, MAX_EPISODES - len(episodes)))
    return EpisodeDataset(
        dataset_id=index.dataset_id,
        source_version=index.source_version,
        layout="neutral",
        episodes=tuple(episodes),
        fps=index.fps,
    )
