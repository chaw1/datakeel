# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Load a frozen manifest and confine its explicit JSONL selectors to local regular files."""

from __future__ import annotations

import hashlib
import json
import stat
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import ValidationError

from datakeel.core.corpus_shift import MAX_CATEGORIES, MAX_GROUPS, ShiftManifest
from datakeel.core.models import BoundaryModel
from datakeel.llm_data.shift_sources import ShardSelection, open_regular

if TYPE_CHECKING:
    from pydantic import JsonValue

_MAX_MANIFEST_BYTES = 1_048_576


class LoadedManifest(BoundaryModel):
    """Keep verified local file selectors beside the digest of the exact declaration bytes."""

    selections: tuple[ShardSelection, ...]
    sha256: str
    manifest: ShiftManifest


def _unique_keys(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    result = dict(pairs)
    if len(result) != len(pairs):
        message = "Manifest contains duplicate JSON keys"
        raise ValueError(message)
    return result


def _resolve(path: Path) -> Path:
    try:
        return path.resolve(strict=True)
    except RuntimeError:
        message = "Local selector contains a symlink loop"
        raise ValueError(message) from None


def _file_identity(path: Path) -> tuple[int, int]:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or _resolve(path) != path:
        message = "Select regular local files for the manifest and all JSONL inputs"
        raise ValueError(message)
    return info.st_dev, info.st_ino


def _select_files(
    directory: Path, manifest: ShiftManifest, manifest_identity: tuple[int, int]
) -> tuple[ShardSelection, ...]:
    used = {manifest_identity}
    selections: list[ShardSelection] = []
    for file in manifest.files:
        relative = Path(file.path)
        if relative.is_absolute() or ".." in relative.parts:
            message = "Shard paths must be relative to the manifest directory"
            raise ValueError(message)
        path = _resolve(directory / relative)
        if not path.is_relative_to(directory):
            message = "Shard path resolves outside the manifest directory"
            raise ValueError(message)
        identity = _file_identity(path)
        if identity in used:
            message = "Duplicate physical input or manifest selected as a shard"
            raise ValueError(message)
        used.add(identity)
        selections.append(ShardSelection(path=path, identity=identity))
    return tuple(selections)


def load_manifest(path: Path) -> LoadedManifest:
    """Read at most 1 MiB, validate the declaration, and pin the raw-byte parent receipt."""
    resolved = _resolve(path)
    identity = _file_identity(resolved)
    with open_regular(resolved, identity) as stream:
        raw = stream.read(_MAX_MANIFEST_BYTES + 1)
    if len(raw) > _MAX_MANIFEST_BYTES:
        message = "Manifest exceeds 1 MiB"
        raise ValueError(message)
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_keys)
        manifest = ShiftManifest.model_validate(value)
    except (UnicodeError, json.JSONDecodeError, RecursionError, ValidationError):
        message = "Invalid UTF-8 JSON manifest or unsupported declaration fields"
        raise ValueError(message) from None
    return LoadedManifest(
        selections=_select_files(resolved.parent, manifest, identity),
        sha256=hashlib.sha256(raw).hexdigest(),
        manifest=manifest,
    )


def check_comparability(reference: ShiftManifest, candidate: ShiftManifest) -> None:
    """Freeze the row-label mapping and bound the joint report before scanning any records."""
    if set(reference.categories) != set(candidate.categories):
        message = "Reference and candidate must declare the same public row categories"
        raise ValueError(message)
    files = (*reference.files, *candidate.files)
    categories = {"overflow", "unknown", *reference.categories, *(file.category for file in files)}
    if len(categories) > MAX_CATEGORIES:
        message = "The two manifests exceed the shared 256-category limit"
        raise ValueError(message)
    if len({(file.source, file.language, file.task) for file in files}) > MAX_GROUPS // 2:
        message = "The two manifests exceed 64 source/language/task strata"
        raise ValueError(message)
