# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Check photo attribution, frame alignment and intentional review cases offline."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from datakeel.core.errors import ValidationError
from datakeel.sample_evidence.models import AnnotationSidecar
from datakeel.sample_evidence.streets import street_scenes, write_field_notes, write_street_evidence


def test_catalog_matches_all_bundled_photos_and_native_box_boundaries(tmp_path: Path) -> None:
    """Open every rendition and check independently recorded image and label geometry."""
    write_street_evidence(tmp_path)
    scenes = street_scenes()
    assert len({scene.name for scene in scenes}) == 8
    assert len(list(tmp_path.glob("*/*/image.jpg"))) == 22
    hashes: set[str] = set()
    for scene in scenes:
        assert scene.source.startswith("https://commons.wikimedia.org/wiki/File:")
        assert scene.author
        assert scene.license == "CC0-1.0"
        assert {330, 960} <= {file.width for file in scene.files}
        for file in scene.files:
            split = {330: "train", 960: "val", 500: "test"}[file.width]
            directory = tmp_path / split / scene.name
            data = (directory / "image.jpg").read_bytes()
            assert sha256(data).hexdigest() == file.sha256
            hashes.add(file.sha256)
            with Image.open(BytesIO(data)) as photo:
                assert photo.format == "JPEG"
                assert photo.size == (file.width, file.height)
                photo.verify()
            assert (directory / "caption.txt").read_text(encoding="utf-8") == scene.caption
            labels = directory / "annotations.json"
            if split == "val" and scene.name == "barcelona":
                assert not labels.exists()
                continue
            sidecar = AnnotationSidecar.model_validate_json(labels.read_bytes())
            assert (sidecar.width, sidecar.height) == (file.width, file.height)
            assert sidecar.annotations
            for annotation in sidecar.annotations:
                x, y, w, h = annotation.bbox
                assert 0 <= x < x + w <= file.width
                assert 0 <= y < y + h <= file.height
    assert len(hashes) == 21


def test_validation_misses_are_separate_from_training_labels(tmp_path: Path) -> None:
    """Keep the tutorial's positive training examples and real omissions distinguishable."""
    write_street_evidence(tmp_path)
    absent: set[str] = set()
    for path in tmp_path.glob("*/**/annotations.json"):
        annotations = AnnotationSidecar.model_validate_json(path.read_bytes()).annotations
        if "person" not in {box.category for box in annotations}:
            assert path.parent.parent.name == "val"
            absent.add(path.parent.name)
    assert absent == {"crosswalk", "kamiyacho", "quebec-winter", "shibuya"}
    winter = tmp_path / "val/quebec-winter/annotations.json"
    assert len(AnnotationSidecar.model_validate_json(winter.read_bytes()).annotations) == 3


def test_field_notes_are_public_photos_with_two_empty_observations(tmp_path: Path) -> None:
    """Ensure the other public image collection cannot fall back to noise textures."""
    paths = write_field_notes(tmp_path)
    assert len(paths) == 16
    assert sum(path.stat().st_size == 0 for path in paths) == 2
    assert {sha256(path.read_bytes()).hexdigest() for path in paths if path.suffix == ".jpg"} == {
        file.sha256 for scene in street_scenes() for file in scene.files if file.width == 960
    }


def test_photo_checksum_mismatch_is_rejected() -> None:
    """Do not silently distribute a substituted photograph under existing credits."""
    scene = street_scenes()[0]
    bad_hash = scene.files[0].model_copy(update={"sha256": "0" * 64})
    with pytest.raises(ValidationError, match="checksum mismatch"):
        scene.photo(bad_hash)
