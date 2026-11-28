# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Confine dataset reads to one root using descriptor-relative, no-follow file opens."""

import os
import shutil
import stat
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

from datakeel.core.errors import ValidationError


@contextmanager
def _open_directory(path: Path) -> Generator[int]:
    absolute = path.absolute()
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(absolute.anchor, flags)
    try:
        for component in absolute.parts[1:]:
            nested = os.open(component, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = nested
        yield descriptor
    finally:
        os.close(descriptor)


def parquet_root(target: Path) -> tuple[Path, str | None]:
    """Select an explicit local target without resolving through a symlinked parent."""
    target = target.absolute()
    with _open_directory(target.parent) as directory:
        mode = os.stat(target.name or ".", dir_fd=directory, follow_symlinks=False).st_mode
    if stat.S_ISDIR(mode):
        return target, None
    if stat.S_ISREG(mode):
        return target.parent, target.name
    message = "Parquet target must be a regular file or directory and must not be a symlink"
    raise ValidationError(message)


def audit_root(target: Path) -> tuple[Path, str | None]:
    """Use a directory, or the parent of an explicitly selected manifest, as the read scope."""
    if target.is_symlink():
        message = "Audit target must not be a symlink"
        raise ValidationError(message)
    target = target.resolve(strict=True)
    if target.is_dir():
        return target, None
    if not target.is_file():
        message = "Audit target must be a directory or manifest file"
        raise ValidationError(message)
    return target.parent, target.name


def relative_name(base: str, value: str) -> str:
    """Normalize manifest references lexically; reject absolute paths and root escapes."""
    path = Path(value)
    normalized = Path(os.path.normpath(str(Path(base) / path)))
    if path.is_absolute() or normalized.is_absolute() or ".." in normalized.parts or "\\" in value:
        message = "Dataset references must stay inside the audit root"
        raise ValidationError(message)
    return normalized.as_posix()


@contextmanager
def open_source(root: Path, relative: str) -> Generator[BinaryIO]:
    """Reject symlinks in every component, including a component replaced during scanning."""
    parts = Path(relative_name(".", relative)).parts
    if not parts:
        message = "Expected a dataset file"
        raise ValidationError(message)
    with _open_directory(root.joinpath(*parts[:-1])) as descriptor:
        file_descriptor = os.open(
            parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptor
        )
        with os.fdopen(file_descriptor, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                message = "Dataset sources must be regular files"
                raise ValidationError(message)
            yield stream


def source_text(root: Path, relative: str) -> str:
    """Read UTF-8 only after enforcing the same root boundary as media reads."""
    with open_source(root, relative) as stream:
        return stream.read().decode("utf-8-sig")


def stage_source(root: Path, relative: str, destination: Path) -> None:
    """Copy bytes into the private audit workspace before operators inspect them."""
    with open_source(root, relative) as source, destination.open("xb") as output:
        shutil.copyfileobj(source, output)


def scan_sources(root: Path, *, suffix: str | None = None) -> tuple[str, ...]:
    """Enumerate deterministically without following directory links or opening linked files."""
    result: list[str] = []
    pending = [Path()]
    while pending:
        relative = pending.pop()
        with (
            _open_directory(root / relative) as descriptor,
            os.scandir(descriptor) as children,
        ):
            for child in children:
                name = relative / child.name
                if child.is_symlink():
                    message = "Dataset symlinks are not allowed"
                    raise ValidationError(message)
                if child.is_dir(follow_symlinks=False):
                    pending.append(name)
                elif suffix is None or name.suffix.lower() == suffix:
                    result.append(name.as_posix())
    return tuple(sorted(result))


def manifest_reference(root: Path, manifest: str, value: str) -> str:
    """Accept manifest-relative references and standard COCO paths relative to the dataset root."""
    nested = relative_name(str(Path(manifest).parent), value)
    try:
        with open_source(root, nested):
            return nested
    except FileNotFoundError:
        fallback = relative_name(".", value)
        if fallback == nested:
            raise
        with open_source(root, fallback):
            return fallback
