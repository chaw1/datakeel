# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Cached generated scenes retain private mutable image and sidecar files per test."""

from pathlib import Path

from datakeel.core.models import FileItem


def test_sample_mutation_cannot_modify_the_worker_source(
    sample: FileItem, sample_source: Path
) -> None:
    """Each test copies bytes and recomputes source identities against its own paths."""
    original = sample_source / "train/scene-0000/image.png"
    copied = Path(sample.path)
    before = original.read_bytes()
    assert copied.read_bytes() == before
    assert (copied.parents[2] / "val/scene-0016/image.png").is_file()
    copied.write_bytes(b"private corrupt image")
    copied.with_name("caption.txt").write_text("private caption")
    assert original.read_bytes() == before
    assert original.with_name("caption.txt").read_text() != "private caption"
