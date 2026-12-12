# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise COCO polygon and uncompressed/LEB128 RLE decoding plus polygon prediction import."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import numpy as np
import pytest

from datakeel.actions.production_catalog_parameters import (
    ImportPredictionsParams,
    RegisterModelParams,
)
from datakeel.core.errors import ValidationError
from datakeel.core.image_orientation import ImageGeometry
from datakeel.core.production_catalog_models import (
    LabelSet,
    PredictionFile,
    ProductionLabel,
    ProductionModel,
)
from datakeel.core.production_models import AnnotationRevision
from datakeel.core.production_prediction_models import PredictionSample
from datakeel.prelabel import (
    decode_coco_rle,
    encode_coco_rle,
    mask_to_polygons,
    parse_coco_segmentation,
)
from datakeel.storage.production_catalog_changes import save_model
from datakeel.storage.production_prediction_parsing import parse_coco
from datakeel.storage.production_predictions import import_predictions
from datakeel.storage.production_rows import ProductionRevisionRow
from tests.storage.production_catalog_fixtures import catalog_project

if TYPE_CHECKING:
    from datakeel.storage.database import Database


def _label_set() -> LabelSet:
    return LabelSet(
        id="ls-seg",
        version=1,
        name="Seg labels",
        labels=(
            ProductionLabel(id="lbl-kernel", name="kernel"),
            ProductionLabel(id="lbl-ear", name="ear"),
        ),
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_coco_rle_roundtrip_uncompressed_and_disconnected_polygons() -> None:
    """LEB128 compressed & uncompressed RLE decode identically and keep disconnected pieces."""
    mask = np.zeros((40, 60), dtype=np.bool_)
    mask[4:16, 6:18] = True
    # Punch a hole inside the first component to ensure only exterior contour is emitted.
    mask[8:12, 10:14] = False
    # Add a second disconnected component.
    mask[22:34, 32:48] = True

    compressed = encode_coco_rle(mask)
    assert isinstance(compressed["counts"], str)
    decoded_compressed = decode_coco_rle(compressed, expected_size=(40, 60))
    assert np.array_equal(decoded_compressed, mask)

    # Verify uncompressed RLE produces the exact same mask.
    flat = mask.ravel(order="F")
    uncompressed_counts: list[int] = []
    cur, run = False, 0
    for px in flat:
        if bool(px) == cur:
            run += 1
        else:
            uncompressed_counts.append(run)
            cur, run = not cur, 1
    uncompressed_counts.append(run)
    decoded_uncompressed = decode_coco_rle(
        {"size": [40, 60], "counts": [*uncompressed_counts]}, expected_size=(40, 60)
    )
    assert np.array_equal(decoded_uncompressed, mask)

    polygons = mask_to_polygons(decoded_compressed, epsilon=0.5)
    assert len(polygons) == 2
    assert all(len(poly) >= 4 for poly in polygons)


@pytest.mark.parametrize("counts", [[1, 2, 1], [0, 1, 2, 1]])
def test_corner_touching_rle_pixels_keep_two_independent_outlines(counts: list[int]) -> None:
    """Each diagonal orientation keeps two unit squares instead of a merged triangle."""
    mask = decode_coco_rle({"size": [2, 2], "counts": [*counts]})
    expected = {
        frozenset(((x, y), (x + 1, y), (x + 1, y + 1), (x, y + 1))) for y, x in np.argwhere(mask)
    }
    for epsilon in (0.0, 1.0):
        polygons = mask_to_polygons(mask, epsilon=epsilon)
        assert len(polygons) == 2
        assert {frozenset(poly) for poly in polygons} == expected


def test_coco_rle_reports_too_many_components_without_truncating() -> None:
    """A mask at the limit keeps all pieces, while overflow rejects only its image."""
    mask = np.zeros((20, 20), dtype=np.bool_)
    mask[:16:2, :16:2] = True
    good = encode_coco_rle(mask)
    mask[18, 18] = True
    bad = encode_coco_rle(mask)
    samples = tuple(
        PredictionSample(id=name, filename=f"{name}.png", width=20, height=20)
        for name in ("bad", "good")
    )
    rows = [
        {"image_id": "bad", "category_id": 1, "segmentation": bad},
        {"image_id": "good", "category_id": 1, "segmentation": good, "score": 0.81},
    ]
    result = parse_coco(
        PredictionFile(filename="pieces.json", content=json.dumps(rows)),
        _label_set(),
        {"1": "kernel"},
        samples,
        allowed_kinds=frozenset({"polygon"}),
    )
    assert [failure.filename for failure in result.failures] == ["bad.png"]
    assert "64" in result.failures[0].message
    (prediction,) = result.predictions
    assert prediction.annotation.sample_id == "good"
    assert len(prediction.annotation.polygons or ()) == 64
    assert prediction.object_confidences == (0.81,) * 64


@pytest.mark.parametrize(
    ("kind", "invalid"),
    [
        ("box", {}),
        ("box", {"segmentation": [[1, 1, 3, 1, 3, 3]]}),
        ("polygon", {"segmentation": []}),
        ("polygon", {"bbox": [0, 0, 1, 1]}),
    ],
)
def test_coco_rejects_incomplete_image_even_with_one_good_object(
    kind: str, invalid: dict[str, object]
) -> None:
    """A low-confidence object lacking usable geometry cannot disappear from a draft."""
    valid = {"bbox": [0, 0, 4, 4], "segmentation": [[0, 0, 4, 0, 4, 4]]}
    rows = [
        {"image_id": "s", "category_id": 1, "score": 0.98, **valid},
        {"image_id": "s", "category_id": 1, "score": 0.01, **invalid},
    ]
    result = parse_coco(
        PredictionFile(filename="mixed.json", content=json.dumps(rows)),
        _label_set(),
        {"1": "kernel"},
        (PredictionSample(id="s", filename="s.png", width=10, height=10),),
        allowed_kinds=frozenset({kind}),
    )
    assert not result.predictions
    assert [failure.filename for failure in result.failures] == ["s.png"]
    assert "annotation 2" in result.failures[0].message


def test_stored_coco_results_use_original_dimensions_and_preserve_score_order() -> None:
    """Rotate stored off-center masks and order scores by boxes then each polygon piece."""
    sample = PredictionSample(
        id="s",
        filename="s.png",
        width=12,
        height=8,
        geometry=ImageGeometry(orientation=6, stored_width=8, stored_height=12),
    )
    mask = np.zeros((12, 8), dtype=np.bool_)
    mask[8, 2] = mask[9, 1] = True
    rows = [
        {"image_id": "s", "category_id": 1, "score": 0.4, "segmentation": encode_coco_rle(mask)},
        {"image_id": "s", "category_id": 1, "score": 0.7, "bbox": [0, 0, 4, 2]},
    ]
    file = PredictionFile(
        filename="stored.json", content=json.dumps(rows), coordinate_frame="stored"
    )
    result = parse_coco(file, _label_set(), {"1": "ear"}, (sample,))
    assert not result.failures
    (prediction,) = result.predictions
    assert prediction.object_confidences == (0.7, 0.4, 0.4)
    assert prediction.confidence == pytest.approx(0.5)
    assert {
        (min(p.x for p in polygon.points), min(p.y for p in polygon.points))
        for polygon in prediction.annotation.polygons or ()
    } == {(2, 1), (3, 2)}
    wrong = file.model_copy(update={"image_width": 12, "image_height": 8})
    assert parse_coco(wrong, _label_set(), {"1": "ear"}, (sample,)).failures


def test_coco_rle_and_polygon_validation_rejects_malformed_inputs() -> None:
    """Mismatched sizes, invalid RLE strings, pixel bombs and out-of-bounds rings fail loudly."""
    with pytest.raises(ValidationError, match="size"):
        decode_coco_rle({"size": [10, 10], "counts": [100]}, expected_size=(10, 20))
    with pytest.raises(ValidationError, match="sum"):
        decode_coco_rle({"size": [10, 10], "counts": [50]})
    with pytest.raises(ValidationError, match="Invalid character"):
        decode_coco_rle({"size": [4, 4], "counts": "!"})
    with pytest.raises(ValidationError, match="maximum allowed pixel"):
        decode_coco_rle({"size": [5000, 5000], "counts": [25_000_000]})
    with pytest.raises(ValidationError, match="outside image bounds"):
        parse_coco_segmentation([[0, 0, 150, 0, 150, 50]], "lbl-kernel", 100, 100)
    with pytest.raises(ValidationError, match="positive area"):
        parse_coco_segmentation([[10, 10, 20, 20, 30, 30]], "lbl-kernel", 100, 100)


def test_coco_segmentation_edge_cases_and_malformed_rle_branches() -> None:
    """Exercise remaining error branches in RLE encoding/decoding and polygon parsing."""
    with pytest.raises(ValidationError, match="2D array"):
        encode_coco_rle(np.zeros((4,), dtype=np.bool_))
    with pytest.raises(ValidationError, match="positive integer size"):
        decode_coco_rle({"size": [0, 10], "counts": []})
    with pytest.raises(ValidationError, match="positive integer size"):
        decode_coco_rle({"size": "bad", "counts": []})
    with pytest.raises(ValidationError, match="Truncated"):
        decode_coco_rle({"size": [4, 4], "counts": "\x60"})
    with pytest.raises(ValidationError, match="compressed string or nonnegative"):
        decode_coco_rle({"size": [4, 4], "counts": [-1, 17]})
    with pytest.raises(ValidationError, match="compressed string or nonnegative"):
        decode_coco_rle({"size": [4, 4], "counts": 123})
    assert parse_coco_segmentation([], "lbl-kernel", 100, 100) == ()
    with pytest.raises(ValidationError, match="list of coordinate rings"):
        parse_coco_segmentation(["bad"], "lbl-kernel", 100, 100)
    with pytest.raises(ValidationError, match="at least three"):
        parse_coco_segmentation([[0, 0, 10, 10]], "lbl-kernel", 100, 100)
    with pytest.raises(ValidationError, match="finite numbers"):
        parse_coco_segmentation([[0, 0, True, 0, 10, 10]], "lbl-kernel", 100, 100)
    with pytest.raises(ValidationError, match="no foreground polygon"):
        parse_coco_segmentation({"size": [10, 10], "counts": [100]}, "lbl-kernel", 10, 10)
    with pytest.raises(ValidationError, match="polygon list or RLE"):
        parse_coco_segmentation("bad", "lbl-kernel", 100, 100)


def test_parse_coco_polygons_and_rle_with_exif_rotation() -> None:
    """COCO polygons and compressed RLE import into upright coordinates with aligned scores."""
    mask = np.zeros((120, 80), dtype=np.bool_)
    mask[20:50, 10:40] = True
    rle = encode_coco_rle(mask)
    doc = {
        "images": [{"id": 1, "file_name": "rotated.jpg", "width": 80, "height": 120}],
        "categories": [
            {"id": 1, "name": "kernel"},
            {"id": 2, "name": "ear"},
        ],
        "annotations": [
            {
                "image_id": 1,
                "category_id": 1,
                "segmentation": [[10, 10, 30, 10, 30, 30, 10, 30, 10, 10]],
                "score": 0.9,
            },
            {
                "image_id": 1,
                "category_id": 2,
                "segmentation": rle,
                "score": 0.8,
            },
        ],
    }
    geometry = ImageGeometry(orientation=6, stored_width=80, stored_height=120)
    sample = PredictionSample(
        id="sample-rot",
        filename="rotated.jpg",
        width=120,
        height=80,
        geometry=geometry,
    )
    result = parse_coco(
        PredictionFile(filename="sam3.json", content=json.dumps(doc)),
        _label_set(),
        {},
        (sample,),
        allowed_kinds=frozenset({"polygon"}),
    )
    assert not result.failures
    assert len(result.predictions) == 1
    pred = result.predictions[0]
    assert pred.annotation.boxes is None
    assert pred.annotation.polygons is not None
    assert len(pred.annotation.polygons) == 2
    # Orientation 6 swaps 80x120 stored -> 120x80 upright display frame.
    assert (pred.annotation.image_width, pred.annotation.image_height) == (120, 80)
    assert pred.object_confidences == (0.9, 0.8)
    for poly in pred.annotation.polygons:
        assert all(0.0 <= pt.x <= 120.0 and 0.0 <= pt.y <= 80.0 for pt in poly.points)


def _sample_rle_coco_payload() -> str:
    mask = np.zeros((80, 100), dtype=np.bool_)
    mask[10:40, 20:60] = True
    return json.dumps(
        {
            "images": [{"id": "sample-0", "file_name": "sample-0.png", "width": 100, "height": 80}],
            "categories": [{"id": 1, "name": "a"}],
            "annotations": [
                {
                    "image_id": "sample-0",
                    "category_id": 1,
                    "segmentation": encode_coco_rle(mask),
                    "score": 0.92,
                }
            ],
        }
    )


def test_import_predictions_accepts_polygon_model_coco_masks(db: Database) -> None:
    """Polygon-capable model imports SAM3-style COCO RLE/polygons into production revisions."""
    fixture = catalog_project(db)
    coco_payload = _sample_rle_coco_payload()
    poly_model = ProductionModel(
        id="sam3-external",
        name="sam3-external",
        version="3.0",
        provider="import",
        capabilities=("polygon",),
    )

    with db.session() as session:
        save_model(session, RegisterModelParams(request_id="mdl-poly", model=poly_model))
        run = import_predictions(
            session,
            ImportPredictionsParams(
                request_id="imp-poly",
                project_id=fixture.project.id,
                model_id="sam3-external",
                format="coco",
                files=(PredictionFile(filename="sam3_rle.json", content=coco_payload),),
            ),
            "local",
        )
        assert not run.failures
        assert len(run.revision_ids) == 1
        row = session.get(ProductionRevisionRow, run.revision_ids[0])
        assert row is not None
        revision = AnnotationRevision.model_validate(row.payload)
        assert revision.annotation.boxes is None
        assert revision.annotation.polygons is not None
        assert len(revision.annotation.polygons) == 1
        assert revision.annotation.polygons[0].category == "a"
        assert revision.confidence == pytest.approx(0.92)
        assert revision.object_confidences == (0.92,)
        with pytest.raises(ValidationError, match="YOLO requires a box model"):
            import_predictions(
                session,
                ImportPredictionsParams(
                    request_id="imp-yolo-fail",
                    project_id=fixture.project.id,
                    model_id="sam3-external",
                    format="yolo",
                    files=(PredictionFile(filename="sample-0.txt", content="0 0.5 0.5 0.2 0.2"),),
                ),
                "local",
            )


def test_mixed_batch_stores_only_complete_images_with_aligned_scores(db: Database) -> None:
    """A bad sibling must not create a partial draft or alter another image's score order."""
    fixture = catalog_project(db)
    model = ProductionModel(
        id="mixed", name="mixed", version="1", provider="import", capabilities=("polygon", "box")
    )
    mask = np.zeros((80, 100), dtype=np.bool_)
    mask[20:25, 25:30] = mask[25:30, 20:25] = True
    rows = [
        {"image_id": "sample-0", "category_id": 1, "bbox": [1, 1, 8, 8], "score": 0.99},
        {"image_id": "sample-0", "category_id": 1, "score": 0.02},
        {
            "image_id": "sample-1",
            "category_id": 1,
            "segmentation": encode_coco_rle(mask),
            "score": 0.61,
        },
        {"image_id": "sample-1", "category_id": 2, "bbox": [1, 1, 8, 8], "score": 0.91},
    ]
    with db.session() as session:
        save_model(session, RegisterModelParams(request_id="mdl-mixed", model=model))
        run = import_predictions(
            session,
            ImportPredictionsParams(
                request_id="mixed-results",
                project_id=fixture.project.id,
                model_id=model.id,
                format="coco",
                category_mapping={"1": "a", "2": "b"},
                files=(PredictionFile(filename="mixed.json", content=json.dumps(rows)),),
            ),
            "local",
        )
        assert [failure.filename for failure in run.failures] == ["sample-0.png"]
        (revision_id,) = run.revision_ids
        row = session.get(ProductionRevisionRow, revision_id)
        assert row is not None
        revision = AnnotationRevision.model_validate(row.payload)
        assert revision.annotation.sample_id == "sample-1"
        assert [box.category for box in revision.annotation.boxes or ()] == ["b"]
        assert [poly.category for poly in revision.annotation.polygons or ()] == ["a", "a"]
        assert revision.object_confidences == (0.91, 0.61, 0.61)
        assert revision.confidence == pytest.approx(0.71)
