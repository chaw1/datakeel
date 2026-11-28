# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Bounds and portable member inventory shared by directory and archive snapshots."""

from __future__ import annotations

import unicodedata
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from pydantic import Field

from datakeel.core.errors import ValidationError
from datakeel.core.models import BoundaryModel
from datakeel.delivery.manifest import safe_relative

if TYPE_CHECKING:
    import gzip
    from typing import BinaryIO

_MIB = 1024**2
_BLOCK = _MIB
_MAX_PATH_DEPTH = 32
_MAX_NAME_BYTES = 255
_DOCUMENTS = frozenset(("MANIFEST.json", "RECORDS.json"))


class PackageLimits(BoundaryModel):
    """Limit physical inventory including implicit parents, materialized bytes and JSON."""

    members: int = Field(default=20_000, gt=0)
    total_bytes: int = Field(default=8 * 1024 * _MIB, gt=0)
    document_bytes: int = Field(default=16 * _MIB, gt=0)
    file_bytes: int = Field(default=8 * 1024 * _MIB, gt=0)
    document_names: frozenset[str] = _DOCUMENTS
    flat: bool = False


class Inventory:
    """Reject duplicate members, filesystem aliases, conflicting ancestors and quota overruns."""

    def __init__(self, limits: PackageLimits) -> None:
        """Keep at most one bounded entry per materialized object."""
        self.limits = limits
        self.paths: dict[str, tuple[str, bool]] = {}
        self.explicit: set[str] = set()
        self.byte_count = 0
        self.document_spellings = {
            name.casefold(): name for name in self.limits.document_names | _DOCUMENTS
        }

    def add(self, name: str, size: int, *, directory: bool) -> None:
        """Reserve the entire path and content in the inventory before opening the payload."""
        path = PurePosixPath(name) if name in _DOCUMENTS else safe_relative(name)
        if not path.parts or len(path.parts) > _MAX_PATH_DEPTH or not name.isprintable():
            msg = "Unsafe delivery member path"
            raise ValidationError(msg)
        if self.limits.flat and (directory or len(path.parts) != 1):
            msg = "Expected flat evidence directory"
            raise ValidationError(msg)
        if name in self.explicit:
            msg = "Duplicate delivery member"
            raise ValidationError(msg)
        self.explicit.add(name)
        for i, part in enumerate(path.parts, start=1):
            prefix = "/".join(path.parts[:i])
            self._reserve(prefix, part, directory=i != len(path.parts) or directory)
        self.byte_count += size
        if size < 0 or size > self.limits.file_bytes or self.byte_count > self.limits.total_bytes:
            msg = "Delivery byte limit exceeded"
            raise ValidationError(msg)
        if name in self.limits.document_names and size > self.limits.document_bytes:
            msg = "Invalid or oversized delivery document"
            raise ValidationError(msg)

    def _reserve(self, path: str, part: str, *, directory: bool) -> None:
        if len(part.encode()) > _MAX_NAME_BYTES or part.endswith((" ", ".")):
            msg = "Unsafe delivery member component"
            raise ValidationError(msg)
        key = unicodedata.normalize("NFC", path.casefold())
        reserved = self.document_spellings.get(key)
        if reserved is not None and (path != reserved or directory):
            msg = "Aliased delivery document"
            raise ValidationError(msg)
        target = (path, directory)
        if self.paths.setdefault(key, target) != target:
            msg = "Ambiguous or conflicting delivery member"
            raise ValidationError(msg)
        if len(self.paths) > self.limits.members:
            msg = "Delivery member limit exceeded"
            raise ValidationError(msg)


def copy_member(source: BinaryIO | gzip.GzipFile, path: Path, size: int) -> None:
    """Materialize exactly the preflighted byte count in bounded memory."""
    with path.open("xb") as target:
        remaining = size
        while remaining:
            chunk = source.read(min(_BLOCK, remaining))
            if not chunk:
                msg = "Truncated delivery member"
                raise ValidationError(msg)
            target.write(chunk)
            remaining -= len(chunk)
