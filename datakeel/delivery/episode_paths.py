# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Read bounded metadata from canonical, descriptor-confined local paths."""

import os
import re
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from datakeel.core.episode_models import MAX_DOCUMENT_BYTES, MAX_EPISODES
from datakeel.core.errors import ValidationError
from datakeel.delivery.audit_paths import open_source, parquet_root


def episode_root(target: str | Path) -> Path:
    """Require a local dataset directory, including no-follow checks on every parent."""
    value = str(target)
    if not value or any(mark in value for mark in (":", "\\", "\0")) or value.startswith("//"):
        msg = "Expected a local LeRobot directory"
        raise ValidationError(msg)
    path = Path(target)
    if ".." in path.parts:
        msg = "LeRobot root must not contain parent traversal"
        raise ValidationError(msg)
    root, name = parquet_root(path)
    if name is not None:
        msg = "LeRobot root must be a directory"
        raise ValidationError(msg)
    return root


def _check_name(relative: str) -> None:
    if any(mark in relative for mark in (":", "\\", "\0")) or any(
        part in {"", ".", ".."} for part in relative.split("/")
    ):
        msg = "Expected a canonical root-relative dataset path"
        raise ValidationError(msg)


def read_document(root: Path, relative: str) -> bytes:
    """Read at most 16 MiB and detect overgrowth on the same open descriptor."""
    _check_name(relative)
    with open_source(root, relative) as stream:
        if os.fstat(stream.fileno()).st_size <= MAX_DOCUMENT_BYTES:
            data = stream.read(MAX_DOCUMENT_BYTES + 1)
            if len(data) <= MAX_DOCUMENT_BYTES:
                return data
    msg = "Episode metadata document exceeds 16 MiB"
    raise ValidationError(msg)


def check_reference(root: Path, relative: str) -> None:
    """Verify a regular local asset without reading media bytes."""
    _check_name(relative)
    with open_source(root, relative):
        pass


@contextmanager
def _directory(path: Path) -> Generator[int]:
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    absolute = path.absolute()
    fd = os.open(absolute.anchor, flags)
    try:
        for component in absolute.parts[1:]:
            child = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _entries(path: Path, pattern: str, *, directory: bool, limit: int) -> list[str]:
    names: list[str] = []
    with _directory(path) as fd, os.scandir(fd) as entries:
        for entry in entries:
            kind = entry.is_dir if directory else entry.is_file
            if not re.fullmatch(pattern, entry.name) or not kind(follow_symlinks=False):
                msg = "Unsupported path or symlink in the LeRobot episode index layout"
                raise ValidationError(msg)
            if len(names) >= limit:
                msg = "LeRobot index directory exceeds entry budget"
                raise ValidationError(msg)
            names.append(entry.name)
    return sorted(names)


def index_shards(root: Path) -> tuple[str, ...]:
    """Enumerate only the two pinned levels under meta/episodes, without traversing data."""
    directory = root / "meta/episodes"
    files: list[str] = []
    chunks = _entries(directory, r"chunk-[0-9]{3}", directory=True, limit=1000)
    for chunk in chunks:
        names = _entries(
            directory / chunk,
            r"file-[0-9]{3}\.parquet",
            directory=False,
            limit=MAX_EPISODES - len(files),
        )
        if not names:
            msg = "Empty chunk in LeRobot episode index layout"
            raise ValidationError(msg)
        files.extend(f"meta/episodes/{chunk}/{name}" for name in names)
    if not files:
        msg = "No LeRobot episode index shards"
        raise ValidationError(msg)
    return tuple(files)
