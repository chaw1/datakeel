# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Read only the regular file selected at validation and digest its exact bounded lines."""

from __future__ import annotations

import hashlib
import os
import stat
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from datakeel.core.corpus_shift import MAX_LINE_BYTES
from datakeel.core.models import BoundaryModel

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator
    from typing import BinaryIO


class ShardSelection(BoundaryModel):
    """Pin the resolved local path and physical identity before opening the scan."""

    path: Path
    identity: tuple[int, int]


@contextmanager
def open_regular(path: Path, expected_identity: tuple[int, int]) -> Generator[BinaryIO]:
    """Reject a replaced selector before reading and avoid blocking on a substituted FIFO."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    descriptor = os.open(path, flags)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or (info.st_dev, info.st_ino) != expected_identity:
            msg = "Local input must still identify the selected regular file"
            raise ValueError(msg)
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            yield stream
    finally:
        os.close(descriptor)


def verified_rows(stream: BinaryIO, expected_sha256: str) -> Iterator[bytes]:
    """Fail at the first over-limit byte, or verify every consumed byte through EOF."""
    revision = hashlib.sha256()
    while raw := stream.readline(MAX_LINE_BYTES + 1):
        if len(raw) > MAX_LINE_BYTES:
            msg = "Physical JSONL line exceeds 1 MiB"
            raise ValueError(msg)
        revision.update(raw)
        yield raw
    if revision.hexdigest() != expected_sha256:
        msg = "JSONL digest does not match the declared revision"
        raise ValueError(msg)
