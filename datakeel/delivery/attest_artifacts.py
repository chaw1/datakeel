# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Bounded local I/O for signed sidecar documents and external evidence files."""

from __future__ import annotations

import os
import stat
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from datakeel.core.release_evidence import MAX_ATTACHMENTS, CreateEvidence, EvidenceInputError
from datakeel.core.release_evidence_facts import (
    EvidenceAttachment,
    ProjectionInputs,
    ReceiptMeasurements,
)
from datakeel.core.release_evidence_sign_json import DOCUMENT_LIMIT as DOC_LIMIT
from datakeel.delivery.attest_package import regular_open_flags
from datakeel.delivery.manifest import file_hash

if TYPE_CHECKING:
    from collections.abc import Generator
    from typing import BinaryIO

SIDE_LIMIT = 1024**3
ATTACHMENT_LIMIT = 512 * 1024**2
_CHUNK = 1024**2
ENVELOPE = "envelope.json"
INDEX = "internal-index.json"
DRAFT = "public-draft.json"
_INPUT_DOCS = ("datasheet", "croissant", "declaration")
_REQUIRED = frozenset({INDEX, DRAFT, ENVELOPE})
_OPTIONAL = frozenset(f"{name}.json" for name in _INPUT_DOCS)
_ATTACHMENT = "attachment."


def _contains(parent: Path, candidate: Path) -> bool:
    # samefile covers case and Unicode aliases on case-insensitive filesystems.
    if candidate.is_relative_to(parent):
        return True
    return parent.exists() and any(
        path.exists() and parent.samefile(path) for path in (candidate, *candidate.parents)
    )


def separate_locations(package: Path, sidecar: Path, credential: Path) -> Path:
    """Resolve trusted input independently and require disjoint source/output trees."""
    root = package.resolve(strict=True)
    side = sidecar.resolve()
    key = credential.parent.resolve(strict=True) / credential.name
    if _contains(root, side) or _contains(side, root):
        message = "package_and_sidecar_must_be_separate"
        raise EvidenceInputError(message)
    if credential.is_symlink() or _contains(root, key) or _contains(side, key):
        message = "key_or_trust_must_be_independent"
        raise EvidenceInputError(message)
    return key


@contextmanager
def _regular(path: Path) -> Generator[BinaryIO]:
    # Walk resolved parent components with pinned directory descriptors. The final
    # component is deliberately unresolved so even a symlink to a regular file fails.
    parent = path.parent
    file_flags = regular_open_flags()
    flags = file_flags | os.O_DIRECTORY
    fd = os.open(parent.anchor, flags)
    try:
        for part in parent.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        expected = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
        if not stat.S_ISREG(expected.st_mode) or expected.st_nlink != 1:
            message = "input_must_be_a_single_link_regular_file"
            raise EvidenceInputError(message)
        file_fd = os.open(path.name, file_flags, dir_fd=fd)
    finally:
        os.close(fd)
    with os.fdopen(file_fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not os.path.samestat(before, expected) or before.st_nlink != 1:
            message = "input_changed_while_opening"
            raise EvidenceInputError(message)
        yield stream
        after = os.fstat(stream.fileno())
        if (before.st_ctime_ns, before.st_size) != (after.st_ctime_ns, after.st_size):
            message = "input_changed_while_reading"
            raise EvidenceInputError(message)


def _read_bounded(stream: BinaryIO) -> bytes:
    if os.fstat(stream.fileno()).st_size <= DOC_LIMIT:
        content = stream.read(DOC_LIMIT + 1)
        if len(content) <= DOC_LIMIT:
            return content
    message = "evidence_document_too_large"
    raise EvidenceInputError(message)


def read_document(path: Path, *, resolved: bool = False) -> bytes:
    """Read one regular document with a bounded allocation, including during growth."""
    location = path if resolved else path.parent.resolve(strict=True) / path.name
    with _regular(location) as stream:
        return _read_bounded(stream)


def read_signing_key(absolute: Path) -> tuple[bytes, os.stat_result]:
    """Retain the identity of the opened key so it cannot be copied as an artifact."""
    with _regular(absolute) as stream:
        return _read_bounded(stream), os.fstat(stream.fileno())


def write_document(path: Path, content: bytes) -> None:
    """Write only bounded documents to the private staging directory."""
    if len(content) > DOC_LIMIT:
        message = "evidence_document_too_large"
        raise EvidenceInputError(message)
    with path.open("xb") as stream:
        stream.write(content)


@contextmanager
def publication(destination: Path) -> Generator[Path]:
    """Publish a complete sibling directory in one same-filesystem rename."""
    if destination.exists() or destination.is_symlink():
        message = "output_already_exists"
        raise EvidenceInputError(message)
    with TemporaryDirectory(prefix=".datakeel-evidence-", dir=destination.parent) as tmp:
        stage = Path(tmp) / "sidecar"
        stage.mkdir(mode=0o700)
        yield stage
        if destination.exists() or destination.is_symlink():
            message = "output_already_exists"
            raise EvidenceInputError(message)
        stage.rename(destination)


def stage_inputs(request: CreateEvidence, stage: Path, key: os.stat_result) -> None:
    """Capture explicit operator files once before building either signed view."""
    for name in _INPUT_DOCS:
        path: Path | None = getattr(request, name)
        if path is not None:
            with _regular(path.parent.resolve(strict=True) / path.name) as stream:
                _exclude_key(stream, key)
                write_document(stage / f"{name}.json", _read_bounded(stream))
    remaining = SIDE_LIMIT - DOC_LIMIT * (len(_REQUIRED) + len(_OPTIONAL))
    used: set[str] = set()
    for item in request.attachments:
        if item.name.casefold() in used:
            message = "duplicate_attachment"
            raise EvidenceInputError(message)
        used.add(item.name.casefold())
        with (
            _regular(item.path.parent.resolve(strict=True) / item.path.name) as src,
            (stage / (_ATTACHMENT + item.name)).open("xb") as dst,
        ):
            _exclude_key(src, key)
            limit = min(remaining, ATTACHMENT_LIMIT)
            if os.fstat(src.fileno()).st_size > limit:
                message = "attachment_budget_exceeded"
                raise EvidenceInputError(message)
            copied = 0
            while chunk := src.read(_CHUNK):
                copied += len(chunk)
                if copied > limit:
                    message = "attachment_budget_exceeded"
                    raise EvidenceInputError(message)
                dst.write(chunk)
            remaining -= copied


def _exclude_key(stream: BinaryIO, key: os.stat_result) -> None:
    if os.path.samestat(os.fstat(stream.fileno()), key):
        message = "signing_key_is_not_an_artifact"
        raise EvidenceInputError(message)


def inventory(side: Path) -> None:
    """Accept only the flat sidecar layout and enforce per-document size limits."""
    entries = tuple(side.iterdir())
    names = {p.name for p in entries}
    if not _REQUIRED.issubset(names) or len(names - _REQUIRED - _OPTIONAL) > MAX_ATTACHMENTS:
        message = "invalid_sidecar_inventory"
        raise EvidenceInputError(message)
    for p in entries:
        if p.name in _REQUIRED | _OPTIONAL:
            if p.stat().st_size > DOC_LIMIT:
                message = "evidence_document_too_large"
                raise EvidenceInputError(message)
        elif not p.name.startswith(_ATTACHMENT) or p.stat().st_size > ATTACHMENT_LIMIT:
            message = "unexpected_sidecar_member"
            raise EvidenceInputError(message)


def projection_inputs(
    side: Path, approved_urls: tuple[str, ...], records: ReceiptMeasurements
) -> ProjectionInputs:
    """Bind the index to the exact snapshots of all originals."""

    def optional(name: str) -> bytes | None:
        path = side / (name + ".json")
        return read_document(path) if path.exists() else None

    attachments = tuple(
        EvidenceAttachment(name=p.name.removeprefix(_ATTACHMENT), sha256=file_hash(p))
        for p in sorted(side.glob(_ATTACHMENT + "*"))
    )
    return ProjectionInputs(
        declaration=optional("declaration"),
        datasheet=optional("datasheet"),
        croissant=optional("croissant"),
        attachments=attachments,
        approved_public_urls=approved_urls,
        record_measurements=records,
    )
