# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Generated annotation fixtures preserve their stated errors and deterministic repair history."""

from hashlib import sha256
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from datakeel.annotation_qa import compare_rework, evaluate_annotations
from datakeel.core.annotation_models import AnnotationBatch
from datakeel.core.errors import ValidationError
from datakeel.sample_annotation_qa import generate_annotation_qa_samples
from scripts.generate_annotation_qa_demo import main


def test_aerial_tiles_match_the_attributed_photo_and_notes(tmp_path: Path) -> None:
    """Sample pixels, boat locations and text spans must all map to their source."""
    samples = generate_annotation_qa_samples(tmp_path)
    root = Path(__file__).parents[1] / "datakeel" / "assets" / "harbor"
    photo = root / "marina.jpg"
    credit = (root / "SOURCE.txt").read_text(encoding="utf-8")
    assert sha256(photo.read_bytes()).hexdigest() in credit
    assert "Enrapture Media" in credit
    assert "CC0 1.0" in credit
    assert len({path.read_bytes() for path in samples.paths}) == 23
    with Image.open(photo) as full:
        assert full.size == (1920, 1253)
        raster = np.asarray(full)
    references = samples.reworked.annotations[::3]
    for path, record in zip(samples.paths, references, strict=True):
        assert record.sample_id == path.name
        left, top = record.attributes["crop_x"], record.attributes["crop_y"]
        assert isinstance(left, int)
        assert isinstance(top, int)
        with Image.open(path) as tile:
            assert tile.size == (record.image_width, record.image_height) == (320, 240)
            expected = raster[top : top + tile.height, left : left + tile.width]
            np.testing.assert_array_equal(np.asarray(tile), expected)
        assert record.boxes
        assert record.spans
        box, span = record.boxes[0], record.spans[0]
        assert box.category == "boat"
        assert box.x1 < 160 < box.x2
        assert box.y1 < 120 < box.y2
        note = record.attributes["note"]
        assert isinstance(note, str)
        assert len(note) == record.text_length
        assert note[span.start : span.end] == "Aster"


def test_aerial_tiles_reject_a_replaced_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A different source photo would silently invalidate every human-selected boat box."""
    replacement = tmp_path / "replacement.jpg"
    replacement.write_bytes(b"unexpected source")
    monkeypatch.setattr("datakeel.sample_annotation_qa._PHOTO", replacement)
    with pytest.raises(ValidationError, match="Harbor photo checksum"):
        generate_annotation_qa_samples(tmp_path / "samples")
    assert not (tmp_path / "samples").exists()


def test_generated_panels_find_ten_error_types_and_measure_repair(tmp_path: Path) -> None:
    """The fictional panel exercises all declared suspicion families and one new regression."""
    samples = generate_annotation_qa_samples(tmp_path)
    result = evaluate_annotations(samples.initial)
    assert len(samples.paths) == 24
    assert {item.code for item in result.findings} == {
        "minority_label",
        "near_duplicate_conflict",
        "invalid_bbox",
        "invalid_span",
        "multilabel_conflict",
        "bbox_size_outlier",
        "bbox_aspect_outlier",
        "bbox_missing",
        "bbox_extra",
        "span_boundary_minority",
    }
    assert len(result.findings) == 19
    comparison = compare_rework(samples.initial, samples.reworked)
    assert (
        comparison.corrected_count,
        comparison.introduced_count,
        comparison.remaining_count,
        comparison.changed_records,
    ) == (19, 1, 0, 12)
    assert (
        AnnotationBatch.model_validate_json((tmp_path / "initial.json").read_text())
        == samples.initial
    )
    first_bytes = [path.read_bytes() for path in samples.paths]
    repeated = generate_annotation_qa_samples(tmp_path)
    assert repeated == samples
    assert [path.read_bytes() for path in repeated.paths] == first_bytes
    assert samples.paths[6].read_bytes() == samples.paths[7].read_bytes()


def test_generator_cli_without_database_writes_portable_panels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The default invocation generates local files without opening a database."""
    monkeypatch.setattr("sys.argv", ["generate", "--output", str(tmp_path)])
    main()
    assert (tmp_path / "initial.json").is_file()
    assert (tmp_path / "reworked.json").is_file()
