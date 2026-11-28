# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Freeze explicit local selectors and verify the exact byte stream used for evidence."""

from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from datakeel.llm_data.streaming import SourceLine

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from datakeel.core.llm_data_models import TrainingSource


@dataclass(frozen=True)
class FrozenSource:
    """Keep the path private and use the full SHA-256 revision in public witnesses."""

    file_id: str
    path: Path
    sha256: str
    size_bytes: int


_MAX_SOURCES = 1024
_MAX_ID_CHARS = 256


def _file_key(path: Path) -> tuple[int, int]:
    details = path.stat()
    if not stat.S_ISREG(details.st_mode):
        msg = "Select regular local files for audit inputs and ledger"
        raise ValueError(msg)
    return details.st_dev, details.st_ino


def freeze_sources(
    sources: Sequence[TrainingSource], ledger_path: Path
) -> tuple[FrozenSource, ...]:
    """Reject ambiguous identities and output aliases before opening any artifacts."""
    if not 1 <= len(sources) <= _MAX_SOURCES:
        msg = f"Select between 1 and {_MAX_SOURCES} local sources"
        raise ValueError(msg)
    ids: set[str] = set()
    keys: set[tuple[int, int]] = set()
    selected: list[tuple[str, Path]] = []
    for source in tuple(sources):
        name = source.file_id
        if not name.strip() or len(name) > _MAX_ID_CHARS or not name.isprintable():
            msg = "Source IDs must be nonblank printable strings of at most 256 characters"
            raise ValueError(msg)
        path = Path(source.path).resolve(strict=True)
        key = _file_key(path)
        if name in ids or key in keys:
            msg = "Duplicate source ID or physical input file"
            raise ValueError(msg)
        ids.add(name)
        keys.add(key)
        selected.append((name, path))
    if ledger_path.is_symlink() or (ledger_path.exists() and _file_key(ledger_path) in keys):
        msg = "Ledger cannot alias a source or name a symbolic link"
        raise ValueError(msg)
    return tuple(_freeze(name, path) for name, path in selected)


def _freeze(name: str, path: Path) -> FrozenSource:
    with path.open("rb") as handle:
        revision = hashlib.file_digest(handle, "sha256").hexdigest()
        size = os.fstat(handle.fileno()).st_size
    return FrozenSource(name, path, revision, size)


def verified_lines(source: FrozenSource, limit: int) -> Iterator[SourceLine]:
    """Drain oversized lines in chunks and verify all bytes before publishing the ledger."""
    revision = hashlib.sha256()
    size = 0
    with source.path.open("rb") as handle:
        number = 0
        while raw := handle.readline(limit + 1):
            number += 1
            line_hash = hashlib.sha256(raw)
            revision.update(raw)
            size += len(raw)
            oversized = len(raw) > limit
            head = b"" if oversized else raw
            while oversized and not raw.endswith(b"\n"):
                raw = handle.readline(65_536)
                if not raw:
                    break
                line_hash.update(raw)
                revision.update(raw)
                size += len(raw)
            yield SourceLine(number, head, line_hash.hexdigest(), oversized)
    if size != source.size_bytes or revision.hexdigest() != source.sha256:
        msg = f"Source revision changed while auditing {source.file_id!r}"
        raise ValueError(msg)
