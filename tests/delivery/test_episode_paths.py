# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Check the document ceiling and local path boundary shared by all episode readers."""

from pathlib import Path

import pytest

from datakeel.core.episode_models import MAX_DOCUMENT_BYTES
from datakeel.delivery.episode_paths import check_reference, episode_root, read_document


def test_bounded_document_accepts_exactly_16_mib(tmp_path: Path) -> None:
    """Enforce the same byte ceiling even for a sparse input."""
    path = tmp_path / "index"
    with path.open("wb") as stream:
        stream.truncate(MAX_DOCUMENT_BYTES)
    assert len(read_document(tmp_path, "index")) == MAX_DOCUMENT_BYTES
    with path.open("ab") as stream:
        stream.write(b"x")
    with pytest.raises(ValueError, match="16 MiB"):
        read_document(tmp_path, "index")


@pytest.mark.parametrize("name", ["/abs", "../out", "sub/../a", "//host/a", "https://x", "a\\b"])
def test_reject_nonlocal_and_noncanonical_references(tmp_path: Path, name: str) -> None:
    """Reject the original spelling before any filesystem lookup normalizes it."""
    with pytest.raises(ValueError, match="root-relative"):
        check_reference(tmp_path, name)


def test_reject_linked_root_and_linked_components(tmp_path: Path) -> None:
    """Both entry selection and later reads recheck directory components."""
    directory = tmp_path / "real"
    directory.mkdir()
    (directory / "record").touch()
    (tmp_path / "alias").symlink_to(directory)
    with pytest.raises((ValueError, OSError), match=r"symlink|directory|symbolic"):
        episode_root(tmp_path / "alias")
    with pytest.raises(OSError, match=r"directory|symbolic"):
        read_document(tmp_path, "alias/record")
