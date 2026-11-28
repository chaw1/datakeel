# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Verify descriptor-bound selection and the byte limit on the exact stream being scanned."""

from __future__ import annotations

import hashlib
import os
from io import BytesIO
from typing import TYPE_CHECKING

import pytest

from datakeel.core.corpus_shift import MAX_LINE_BYTES
from datakeel.llm_data.shift_manifest import load_manifest
from datakeel.llm_data.shift_sources import open_regular, verified_rows
from tests.llm_data.test_shift_inputs import manifest

if TYPE_CHECKING:
    from pathlib import Path


def _identity(path: Path) -> tuple[int, int]:
    metadata = path.stat()
    return metadata.st_dev, metadata.st_ino


def test_contained_symlink_can_select_a_regular_shard(tmp_path: Path) -> None:
    """A stable symlink to an in-directory target yields the selected handle's exact bytes."""
    target = tmp_path / "shard.jsonl"
    data = b'{"id":"a"}\r\n{"id":"b"}'
    target.write_bytes(data)
    link = tmp_path / "alias.jsonl"
    link.symlink_to(target.name)
    declaration = {
        "path": link.name,
        "format": "instruction",
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    loaded = load_manifest(manifest(tmp_path / "manifest.json", [declaration]))
    (selected,) = loaded.selections
    assert selected.path == target.resolve()
    with open_regular(selected.path, selected.identity) as stream:
        assert list(verified_rows(stream, hashlib.sha256(data).hexdigest())) == [
            b'{"id":"a"}\r\n',
            b'{"id":"b"}',
        ]


def test_replacing_selected_file_with_external_symlink_fails_before_read(tmp_path: Path) -> None:
    """Reject a different opened inode even if its bytes have the expected digest."""
    root = tmp_path / "inputs"
    root.mkdir()
    inside = root / "chosen.jsonl"
    outside = tmp_path / "other.jsonl"
    inside.write_bytes(b"same")
    outside.write_bytes(b"same")
    identity = _identity(inside)
    inside.unlink()
    inside.symlink_to(outside)
    with pytest.raises(ValueError, match="selected regular file"), open_regular(inside, identity):
        pytest.fail("Substituted bytes became readable")


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="OS has no named FIFO primitive")
def test_substituted_fifo_is_opened_nonblocking_and_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Guard the test itself against blocking if the implementation drops the open flag."""
    path = tmp_path / "shard.jsonl"
    path.touch()
    identity = _identity(path)
    path.unlink()
    os.mkfifo(path)
    native_open = os.open

    def checked_open(selected: Path, flags: int) -> int:
        assert flags & os.O_NONBLOCK
        return native_open(selected, flags)

    monkeypatch.setattr(os, "open", checked_open)
    with pytest.raises(ValueError, match="regular file"), open_regular(path, identity):
        pytest.fail("FIFO became a readable corpus input")


def test_over_limit_row_exits_without_draining_remaining_bytes() -> None:
    """Bound work even if the rest of an oversized physical row never terminates."""
    stream = BytesIO(b"a" * (2 * MAX_LINE_BYTES))
    with pytest.raises(ValueError, match="exceeds 1 MiB"):
        next(verified_rows(stream, "0" * 64))
    assert stream.tell() == MAX_LINE_BYTES + 1


def test_open_handle_in_place_changes_must_still_match_the_selected_digest(tmp_path: Path) -> None:
    """An inode match permits a read while the manifest digest decides its integrity."""
    path = tmp_path / "source.jsonl"
    path.write_bytes(b"first")
    fingerprint = hashlib.sha256(b"first").hexdigest()
    identity = _identity(path)
    path.write_bytes(b"second")
    with (
        open_regular(path, identity) as stream,
        pytest.raises(ValueError, match="digest"),
    ):
        list(verified_rows(stream, fingerprint))
