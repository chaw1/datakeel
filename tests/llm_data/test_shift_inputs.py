# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Generate local, digest-pinned manifests without using the production loader."""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING
from uuid import UUID

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from pathlib import Path


def instruction(index: int, category: str = "common") -> dict[str, object]:
    """Construct an independently identifiable record with a permitted public review handle."""
    return {
        "id": f"private-document-{index}",
        "category": category,
        "instruction": f"Summarize reading {index}.",
        "output": f"Reading {index}.",
        "review_ref": str(UUID(int=index, version=4)),
    }


def shard(
    path: Path,
    rows: Iterable[object],
    *,
    source: str = "east",
    record_format: str = "instruction",
    **metadata: object,
) -> dict[str, object]:
    """Write UTF-8 JSONL once and independently pin every byte including newlines."""
    path.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with path.open("wb") as stream:
        for row in rows:
            raw = (json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
            digest.update(raw)
            stream.write(raw)
    return {
        "path": path.name,
        "format": record_format,
        "sha256": digest.hexdigest(),
        "source": source,
        "revision": "r1",
        **metadata,
    }


def manifest(
    path: Path,
    files: Sequence[dict[str, object]],
    *,
    categories: Sequence[str] = ("common", "less", "rare"),
    **metadata: object,
) -> Path:
    """Write a manifest with explicit categories, version, and local file list."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": "v1", "categories": categories, "files": files, **metadata}
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def file_sha256(path: Path) -> str:
    """Compute the revision over the exact file bytes using a test-side oracle."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()
