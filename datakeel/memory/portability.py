# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Strict, redacted memory archives and deterministic import plans without persistence."""

import json
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

from pydantic import ValidationError as ModelValidationError
from pydantic import field_validator

from datakeel.core.errors import ValidationError
from datakeel.core.memory_models import MemoryCreate, MemoryEntry, MemoryWrite
from datakeel.core.models import BoundaryModel
from datakeel.core.pii import redact_pii
from datakeel.memory.consolidation import normalize

type ExportScope = Literal["all", "global", "dataset"]


class PortableMemory(MemoryWrite):
    """Carry content and scope only, without private provenance or reinforcement history."""

    @field_validator("dataset_id")
    @classmethod
    def safe_scope(cls, value: str | None) -> str | None:
        """Reject sensitive or blank scope IDs instead of silently changing their identity."""
        if value is not None and (not value.strip() or redact_pii(value) != value):
            msg = "A portable dataset ID must be nonblank and contain no sensitive values"
            raise ValueError(msg)
        return value


class MemoryArchive(BoundaryModel):
    """Version the minimal, explicit JSON portability contract."""

    version: Literal[1]
    memories: tuple[PortableMemory, ...]

    @field_validator("version", mode="before")
    @classmethod
    def integer_version(cls, value: object) -> int:
        """Do not accept JSON booleans or floats as a literal integer version."""
        if isinstance(value, bool) or not isinstance(value, int):
            msg = "Memory archive version must be an integer"
            raise ValidationError(msg)
        return value


class MemoryImportPlan(BoundaryModel):
    """Keep dry-run decisions identical to the requests sent through the write service."""

    requests: tuple[MemoryCreate, ...]
    skipped: int


class MemoryImportResult(BoundaryModel):
    """Report counts without echoing imported content or private scope values."""

    imported: int
    skipped: int
    dry_run: bool


def export_archive(
    entries: list[MemoryEntry], *, scope: ExportScope = "all", dataset_id: str | None = None
) -> MemoryArchive:
    """Filter exact scopes, exclude archives, and reapply shared redaction to legacy content."""
    if scope == "global" and dataset_id is not None:
        msg = "Global scope cannot be combined with --dataset-id"
        raise ValidationError(msg)
    selected = [
        _portable_entry(item)
        for item in entries
        if not item.archived
        and (dataset_id is None or item.dataset_id == dataset_id)
        and (scope != "global" or item.dataset_id is None)
        and (scope != "dataset" or item.dataset_id is not None)
    ]
    return MemoryArchive(
        version=1,
        memories=tuple(sorted(selected, key=lambda item: (item.dataset_id or "", item.content))),
    )


def _portable_entry(entry: MemoryEntry) -> PortableMemory:
    try:
        return PortableMemory(
            content=redact_pii(entry.content, replacement="[REDACTED]"), dataset_id=entry.dataset_id
        )
    except ModelValidationError:
        msg = "Cannot export invalid memory content or a sensitive dataset ID"
        raise ValidationError(msg) from None


def read_archive(path: Path) -> MemoryArchive:
    """Reject invalid documents without including their potentially sensitive values in errors."""
    try:
        return MemoryArchive.model_validate_json(path.read_bytes(), strict=True)
    except (OSError, ModelValidationError):
        msg = "Invalid memory archive: expected version 1 and memories with content/scope only"
        raise ValidationError(msg) from None


def write_archive(path: Path, archive: MemoryArchive) -> None:
    """Atomically publish UTF-8 JSON with private file permissions and no partial output."""
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(archive.model_dump_json(indent=2) + "\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _identity(content: str, dataset_id: str | None) -> str:
    return json.dumps([dataset_id, normalize(content)], ensure_ascii=False, separators=(",", ":"))


def plan_import(archive: MemoryArchive, existing: list[MemoryEntry]) -> MemoryImportPlan:
    """Deduplicate redacted content within a scope, preserving distinct scopes and tombstones."""
    seen = {
        _identity(redact_pii(item.content, replacement="[REDACTED]"), item.dataset_id)
        for item in existing
    }
    requests: list[MemoryCreate] = []
    for item in archive.memories:
        content = redact_pii(item.content, replacement="[REDACTED]")
        identity = _identity(content, item.dataset_id)
        if identity in seen:
            continue
        seen.add(identity)
        requests.append(
            MemoryCreate(
                content=content,
                dataset_id=item.dataset_id,
                idempotency_key="memory-import-v1-" + sha256(identity.encode()).hexdigest(),
            )
        )
    return MemoryImportPlan(requests=tuple(requests), skipped=len(archive.memories) - len(requests))
