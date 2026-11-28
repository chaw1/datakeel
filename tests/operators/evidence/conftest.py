# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Generated local sidecars shared by evidence operator unit tests."""

from pathlib import Path

import pytest

from datakeel.core.models import FileItem
from datakeel.sample_evidence import generate_samples
from tests.operators.evidence.helpers import paired_file


@pytest.fixture(scope="session")
def sample_source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Generate one immutable source corpus per worker for independent scene copies."""
    directory = tmp_path_factory.mktemp("evidence-source")
    generate_samples(directory, 20)
    return directory


@pytest.fixture
def sample(tmp_path: Path, sample_files: tuple[tuple[Path, bytes], ...]) -> FileItem:
    """Materialize private bytes for every scene, including the validation gap sample."""
    for directory in {relative.parent for relative, _ in sample_files}:
        (tmp_path / directory).mkdir(parents=True, exist_ok=True)
    for relative, content in sample_files:
        (tmp_path / relative).write_bytes(content)
    return paired_file(tmp_path, "train/scene-0000/image.png")


@pytest.fixture(scope="session")
def sample_files(sample_source: Path) -> tuple[tuple[Path, bytes], ...]:
    """Cache a bounded twenty-scene corpus as immutable bytes without per-test source I/O."""
    return tuple(
        (path.relative_to(sample_source), path.read_bytes())
        for path in sorted(sample_source.rglob("*"))
        if path.is_file()
    )
