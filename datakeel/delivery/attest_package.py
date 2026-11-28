# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Read an untrusted local package once into a bounded private verification snapshot."""

import os
import stat
import tempfile
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from pathlib import Path

from datakeel.core.errors import ValidationError
from datakeel.delivery.attest_package_limits import Inventory, PackageLimits, copy_member
from datakeel.delivery.attest_package_tar import snapshot_tar

__all__ = ["PackageLimits", "package_snapshot", "regular_open_flags"]

_DEFAULT_LIMITS = PackageLimits()
type Entry = tuple[str, int, str, os.stat_result]


def regular_open_flags() -> int:
    """Require descriptor-relative, no-follow opens before handling untrusted files."""
    if os.open not in os.supports_dir_fd or not hasattr(os, "O_NOFOLLOW"):
        msg = "Offline attestation requires POSIX descriptor-relative no-follow I/O"
        raise ValidationError(msg)
    return os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW


def _unchanged(original: os.stat_result, current: os.stat_result) -> None:
    def stamp(value: os.stat_result) -> tuple[int, ...]:
        return (
            value.st_dev,
            value.st_ino,
            value.st_mode,
            value.st_size,
            value.st_nlink,
            value.st_ctime_ns,
            value.st_mtime_ns,
        )

    if stamp(original) != stamp(current):
        msg = "Delivery input changed during snapshot"
        raise ValidationError(msg)


def _directory(info: os.stat_result) -> bool:
    if stat.S_ISDIR(info.st_mode):
        return True
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        msg = "Delivery must contain only directories and single-link regular files"
        raise ValidationError(msg)
    return False


@contextmanager
def _open(path: Path | str, parent_fd: int | None, expected: os.stat_result) -> Generator[int]:
    flags = regular_open_flags() | (os.O_DIRECTORY if _directory(expected) else 0)
    descriptor = os.open(path, flags, dir_fd=parent_fd)
    try:
        _unchanged(expected, os.fstat(descriptor))
        yield descriptor
        _unchanged(expected, os.fstat(descriptor))
    finally:
        os.close(descriptor)


def _entries(descriptor: int, prefix: str = "") -> Iterator[Entry]:
    with os.scandir(descriptor) as entries:
        for entry in entries:
            name = prefix + entry.name
            info = entry.stat(follow_symlinks=False)
            directory = _directory(info)
            yield name, descriptor, entry.name, info
            if directory:
                with _open(entry.name, descriptor, info) as child:
                    yield from _entries(child, name + "/")


def _snapshot_directory(descriptor: int, root: Path, limits: PackageLimits) -> None:
    inventory = Inventory(limits)
    members: dict[str, os.stat_result] = {}
    for name, _, _, info in _entries(descriptor):
        directory = stat.S_ISDIR(info.st_mode)
        inventory.add(name, 0 if directory else info.st_size, directory=directory)
        members[name] = info
    for name, parent_fd, component, info in _entries(descriptor):
        expected = members.pop(name, None)
        if expected is None:
            msg = "Delivery inventory changed during snapshot"
            raise ValidationError(msg)
        _unchanged(expected, info)
        target = root / name
        if stat.S_ISDIR(info.st_mode):
            target.mkdir()
        else:
            with (
                _open(component, parent_fd, expected) as source,
                os.fdopen(source, "rb", closefd=False) as raw,
            ):
                copy_member(raw, target, expected.st_size)
    if members:
        msg = "Delivery member disappeared during snapshot"
        raise ValidationError(msg)


@contextmanager
def package_snapshot(
    source: Path, *, limits: PackageLimits = _DEFAULT_LIMITS, directory_only: bool = False
) -> Generator[Path]:
    """Yield private local bytes for both subject hashing and the pre-existing six checks."""
    info = source.lstat()
    directory = _directory(info)
    if directory_only and not directory:
        msg = "Expected a sidecar directory"
        raise ValidationError(msg)
    # Bound the raw container as well as expansion, including gzip header/padding overhead.
    if not directory and info.st_size > limits.total_bytes + limits.members * 18_432 + 10_240:
        msg = "Delivery archive byte limit exceeded"
        raise ValidationError(msg)
    with tempfile.TemporaryDirectory(prefix="datakeel-attest-") as temporary:
        root = Path(temporary)
        if directory and root.resolve().is_relative_to(source.resolve()):
            msg = "Verification temporary directory must be outside the package"
            raise ValidationError(msg)
        with _open(source, None, info) as descriptor:
            if directory:
                _snapshot_directory(descriptor, root, limits)
            else:
                with os.fdopen(descriptor, "rb", closefd=False) as raw:
                    snapshot_tar(raw, root, limits)
        yield root
