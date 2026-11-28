# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Two-pass bounded reader for Datakeel tar and gzip/PAX exports."""

import gzip
import tarfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from datakeel.core.errors import ValidationError
from datakeel.delivery.attest_package_limits import Inventory, PackageLimits, copy_member

type Archive = BinaryIO | gzip.GzipFile
_BLOCK = tarfile.BLOCKSIZE
_PAX_LIMIT = 16 * 1024
_TAIL_LIMIT = tarfile.RECORDSIZE
_ALLOWED_PAX = frozenset(
    (b"path", b"mtime", b"atime", b"ctime", b"uid", b"gid", b"uname", b"gname")
)


@dataclass(frozen=True)
class _Member:
    name: str
    offset: int
    size: int
    directory: bool


def _pax_path(stream: Archive, size: int) -> str | None:
    # Read only local POSIX path and informational attributes. Size overrides, GNU sparse
    # mappings and nested headers would change where the next payload begins.
    if not 0 < size <= _PAX_LIMIT:
        msg = "Oversized or invalid tar extended header"
        raise ValidationError(msg)
    data = stream.read(size)
    pos = 0
    seen: set[bytes] = set()
    path = None
    while pos < len(data):
        separator = data.find(b" ", pos, pos + 8)
        digits = data[pos:separator]
        if separator < 0 or not digits.isdigit():
            msg = "Invalid tar extended record length"
            raise ValidationError(msg)
        end = pos + int(digits)
        if end > len(data) or end <= separator + 1 or data[end - 1 : end] != b"\n":
            msg = "Truncated tar extended record"
            raise ValidationError(msg)
        key, equals, value = data[separator + 1 : end - 1].partition(b"=")
        if not equals or key not in _ALLOWED_PAX or key in seen:
            msg = "Unsupported or repeated tar extended attribute"
            raise ValidationError(msg)
        if key == b"path":
            path = value.decode("utf-8")
        seen.add(key)
        pos = end
    stream.seek((-size) % _BLOCK, 1)
    return path


def _end_of_tar(stream: Archive) -> None:
    # Validate the second zero block, bounded record padding and gzip trailer.
    tail = stream.read(_TAIL_LIMIT + 1)
    if not _BLOCK <= len(tail) <= _TAIL_LIMIT or len(tail) % _BLOCK or any(tail):
        msg = "Invalid end of tar or trailing delivery data"
        raise ValidationError(msg)


def _header(stream: Archive) -> tarfile.TarInfo | None:
    raw = stream.read(_BLOCK)
    if raw == bytes(_BLOCK):
        _end_of_tar(stream)
        return None
    return tarfile.TarInfo.frombuf(raw, "utf-8", "strict")


def _members(stream: Archive, limits: PackageLimits) -> list[_Member]:
    inventory = Inventory(limits)
    result: list[_Member] = []
    while (header := _header(stream)) is not None:
        name = None
        if header.type == tarfile.XHDTYPE:
            name = _pax_path(stream, header.size)
            header = _header(stream)
            if header is None:
                msg = "Missing member after tar extended header"
                raise ValidationError(msg)
        if header.type not in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE):
            msg = "Tar members must be regular files or directories"
            raise ValidationError(msg)
        if header.isdir() and header.size:
            msg = "Tar directory has nonzero size"
            raise ValidationError(msg)
        actual = header.name if name is None else name
        if header.isdir():
            actual = actual.removesuffix("/")
        inventory.add(actual, header.size, directory=header.isdir())
        result.append(_Member(actual, stream.tell(), header.size, header.isdir()))
        stream.seek(header.size + (-header.size) % _BLOCK, 1)
    return result


def _unpack(stream: Archive, root: Path, limits: PackageLimits) -> None:
    for member in _members(stream, limits):
        path = root / member.name
        if member.directory:
            path.mkdir(parents=True, exist_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            stream.seek(member.offset)
            copy_member(stream, path, member.size)


def snapshot_tar(raw: BinaryIO, root: Path, limits: PackageLimits) -> None:
    """Preflight the complete member inventory, then copy regular payloads from the same handle."""
    signature = raw.read(2)
    raw.seek(0)
    try:
        if signature == b"\x1f\x8b":
            with gzip.GzipFile(fileobj=raw, mode="rb") as stream:
                _unpack(stream, root, limits)
        else:
            _unpack(raw, root, limits)
    except (tarfile.TarError, EOFError, zlib.error, gzip.BadGzipFile) as exc:
        msg = "Invalid or truncated delivery archive"
        raise ValidationError(msg) from exc
