# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Regression tests for zero-dependency FiftyOne and Hugging Face imagefolder audits."""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Any

import pytest
from PIL import Image

from datakeel.cli import main
from datakeel.core.annotation_models import AnnotationBox, AnnotationRecord
from datakeel.core.models import FileItem
from datakeel.core.training_export_models import TrainingExport, TrainingExportItem
from datakeel.training.export_hf import write_hf_imagefolder

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


@pytest.fixture
def invoke(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Callable[..., tuple[int, str]]:
    """Run datakeel audit isolated from configured database and routing settings."""
    monkeypatch.setenv("DATAKEEL_DATABASE_URL", "postgresql://do-not-contact.invalid/fixture")
    monkeypatch.setenv("DATAKEEL_MODEL_ROUTING_FILE", "/missing/fixture-routing.yaml")

    def run(*args: str) -> tuple[int, str]:
        monkeypatch.setattr("sys.argv", ["datakeel", "audit", *args])
        code = 0
        try:
            main()
        except SystemExit as error:
            code = int(error.code or 0)
        output = capsys.readouterr()
        assert output.err == ""
        return code, output.out

    return run


def _image(root: Path, name: str, color: str = "red", size: tuple[int, int] = (48, 48)) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def _document(output: str) -> dict[str, Any]:
    return json.loads(output)


def test_fiftyone_auto_detect_detections_and_cross_split_leakage(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """FiftyOneDataset exports auto-detect, convert normalized boxes, and catch leakage."""
    _image(tmp_path, "data/a.png", "red")
    _image(tmp_path, "data/b.png", "red")
    (tmp_path / "metadata.json").write_text(
        json.dumps({"name": "warehouse", "media_type": "image"}), encoding="utf-8"
    )
    samples = {
        "samples": [
            {
                "filepath": "data/a.png",
                "tags": ["train"],
                "metadata": {"width": 48, "height": 48},
                "ground_truth": {
                    "_cls": "Detections",
                    "detections": [
                        {
                            "_cls": "Detection",
                            "label": "pallet",
                            "bounding_box": [0.1, 0.2, 0.5, 0.5],
                        }
                    ],
                },
            },
            {
                "filepath": "data/b.png",
                "tags": ["test"],
                "metadata": {"width": 48, "height": 48},
                "ground_truth": {
                    "_cls": "Detections",
                    "detections": [],
                },
            },
        ]
    }
    (tmp_path / "samples.json").write_text(json.dumps(samples), encoding="utf-8")

    code, output = invoke(str(tmp_path), "--json", "--fail-on-leakage")
    result = _document(output)
    assert code == 1
    assert result["format"] == "fiftyone"
    assert result["splits"] == {"test": 1, "train": 1}
    assert result["quality"]["dimensions"]["annotation"]["score"] == 100
    assert {pair["kind"] for pair in result["leakage"]["pairs"]} == {"exact", "image"}
    assert result["gate_failures"] == ["cross_split_leakage"]
    assert str(tmp_path) not in output

    _image(tmp_path, "data/b.png", "blue")
    clean_code, clean_output = invoke(str(tmp_path), "--json", "--fail-on-leakage")
    assert clean_code == 0
    assert _document(clean_output)["leakage"]["pairs"] == []


def test_fiftyone_classifications_groups_and_validation_tag(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """FiftyOne Classification/Classifications, validation alias, and Group IDs work offline."""
    _image(tmp_path, "data/left.png", "red")
    _image(tmp_path, "data/right.png", "blue")
    samples = {
        "samples": [
            {
                "filepath": "data/left.png",
                "tags": ["train"],
                "group": {"_cls": "Group", "id": "scene-42", "name": "left"},
                "ground_truth": {"_cls": "Classification", "label": "bay"},
            },
            {
                "filepath": "data/right.png",
                "tags": ["validation"],
                "group": {"_cls": "Group", "id": "scene-42", "name": "right"},
                "ground_truth": {
                    "_cls": "Classifications",
                    "classifications": [{"_cls": "Classification", "label": "dock"}],
                },
            },
        ]
    }
    manifest = tmp_path / "samples.json"
    manifest.write_text(json.dumps(samples), encoding="utf-8")

    code, output = invoke(str(manifest), "--json", "--fail-on-leakage")
    result = _document(output)
    assert code == 1
    assert result["format"] == "fiftyone"
    assert result["splits"] == {"train": 1, "val": 1}
    assert result["quality"]["dimensions"]["annotation"]["score"] == 100
    assert {pair["kind"] for pair in result["leakage"]["pairs"]} == {"group"}


def test_fiftyone_rejects_invalid_boxes_and_conflicting_splits(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """Out-of-bounds normalized boxes and conflicting split tags fail closed."""
    dataset = tmp_path / "fo"
    _image(dataset, "data/a.png", "red")
    bad_box = {
        "samples": [
            {
                "filepath": "data/a.png",
                "tags": ["train"],
                "ground_truth": {
                    "_cls": "Detections",
                    "detections": [{"label": "car", "bounding_box": [0.8, 0.8, 0.5, 0.5]}],
                },
            }
        ]
    }
    (dataset / "samples.json").write_text(json.dumps(bad_box), encoding="utf-8")
    assert invoke(str(dataset), "--format", "fiftyone", "--json")[0] == 2

    conflict = {"samples": [{"filepath": "data/a.png", "tags": ["train", "test"]}]}
    (dataset / "samples.json").write_text(json.dumps(conflict), encoding="utf-8")
    code, out = invoke(str(dataset), "--format", "fiftyone", "--json")
    assert code == 2
    assert "conflicting split" in _document(out)["error"]["message"]


def test_fiftyone_rejects_bad_dimensions_traversal_and_video_media(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """Dimension mismatches, path escapes, and non-image FiftyOne exports fail with exit 2."""
    dataset = tmp_path / "fo"
    _image(dataset, "data/a.png", "red")
    bad_dims = {
        "samples": [
            {"filepath": "data/a.png", "tags": ["train"], "metadata": {"width": 64, "height": 64}}
        ]
    }
    (dataset / "samples.json").write_text(json.dumps(bad_dims), encoding="utf-8")
    assert invoke(str(dataset), "--format", "fiftyone", "--json")[0] == 2

    traversal = {"samples": [{"filepath": "../outside.png", "tags": ["train"]}]}
    (dataset / "samples.json").write_text(json.dumps(traversal), encoding="utf-8")
    assert invoke(str(dataset), "--format", "fiftyone", "--json")[0] == 2

    valid = {"samples": [{"filepath": "data/a.png", "tags": ["train"]}]}
    (dataset / "samples.json").write_text(json.dumps(valid), encoding="utf-8")
    (dataset / "metadata.json").write_text(
        json.dumps({"name": "clips", "media_type": "video"}), encoding="utf-8"
    )
    code, out = invoke(str(dataset), "--format", "fiftyone", "--json")
    assert code == 2
    assert "image datasets only" in _document(out)["error"]["message"]


def _build_hf_export(tmp_path: Path) -> Path:
    source = tmp_path / "src"
    specs = (("s1", "train", "red"), ("s2", "val", "blue"), ("s3", "test", "green"))
    items: list[TrainingExportItem] = []
    for sample_id, split, color in specs:
        img = _image(source, f"{sample_id}.png", color)
        raw = img.read_bytes()
        file_item = FileItem(
            id=sample_id,
            path=str(img),
            filename=f"{sample_id}.png",
            size=len(raw),
            sha256=hashlib.sha256(raw).hexdigest(),
            modality="image",
        )
        annotation = AnnotationRecord(
            sample_id=sample_id,
            annotator_id="reviewer-1",
            labels=("crate",) if split != "test" else (),
            boxes=(AnnotationBox(category="crate", x1=2, y1=4, x2=24, y2=30),)
            if split == "train"
            else (),
            image_width=48,
            image_height=48,
        )
        items.append(TrainingExportItem(file=file_item, split=split, annotation=annotation))
    export_dir = tmp_path / "hf_export"
    export = TrainingExport(
        dataset_id="ds-1",
        version_id="ver-1",
        split_set_id="sp-1",
        seed=7,
        format="hf_imagefolder",
        items=tuple(items),
    )
    write_hf_imagefolder(export, export_dir)
    return export_dir


def test_hf_imagefolder_roundtrip_with_native_exporter_and_leakage_gate(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """Packages emitted by Datakeel write_hf_imagefolder round-trip cleanly into datakeel audit."""
    export_dir = _build_hf_export(tmp_path)
    code, output = invoke(str(export_dir), "--json", "--fail-on-leakage")
    result = _document(output)
    assert code == 0
    assert result["format"] == "hf-imagefolder"
    assert result["splits"] == {"test": 1, "train": 1, "val": 1}
    assert result["quality"]["dimensions"]["annotation"]["score"] == 100
    assert result["leakage"]["pairs"] == []

    train_meta = (export_dir / "train/metadata.jsonl").read_text(encoding="utf-8").splitlines()
    train_row = json.loads(train_meta[0])
    train_img = export_dir / "train" / train_row["file_name"]
    (export_dir / "test/leaked.png").write_bytes(train_img.read_bytes())
    leaked_row = dict(train_row, file_name="leaked.png", sample_id="leaked")
    test_meta = export_dir / "test/metadata.jsonl"
    test_meta.write_text(
        test_meta.read_text(encoding="utf-8") + json.dumps(leaked_row) + "\n", encoding="utf-8"
    )
    leak_code, leak_output = invoke(str(export_dir), "--json", "--fail-on-leakage")
    leak_result = _document(leak_output)
    assert leak_code == 1
    assert leak_result["gate_failures"] == ["cross_split_leakage"]
    assert {pair["kind"] for pair in leak_result["leakage"]["pairs"]} == {"exact", "image"}


def test_hf_imagefolder_generic_validation_folder_and_corrupt_image(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """Generic HF imagefolder supports validation/, extra columns, and scores corrupt media."""
    _image(tmp_path, "train/good.png", "red")
    (tmp_path / "train/metadata.jsonl").write_text(
        json.dumps({"file_name": "good.png", "label": "cat", "caption": "extra ignored"}) + "\n",
        encoding="utf-8",
    )
    val_dir = tmp_path / "validation"
    val_dir.mkdir()
    (val_dir / "corrupt.png").write_bytes(b"not-a-valid-png")
    (val_dir / "metadata.jsonl").write_text(
        json.dumps({"file_name": "corrupt.png", "label": 1}) + "\n", encoding="utf-8"
    )

    code, output = invoke(str(tmp_path), "--json", "--fail-under", "95")
    result = _document(output)
    assert code == 1
    assert result["format"] == "hf-imagefolder"
    assert result["splits"] == {"train": 1, "val": 1}
    assert result["gate_failures"] == ["score_below_threshold"]
    assert any(issue["code"] == "image_unreadable" for issue in result["quality"]["issues"])


def test_hf_imagefolder_rejects_bad_dimensions_out_of_bounds_box_and_traversal(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """Mismatched geometry, out-of-bounds boxes, and root escapes fail with exit 2."""
    dataset = tmp_path / "hf"
    _image(dataset, "train/a.png", "red")
    meta = dataset / "train/metadata.jsonl"

    # 1. Dimension mismatch
    meta.write_text(
        json.dumps({"file_name": "a.png", "width": 64, "height": 64}) + "\n", encoding="utf-8"
    )
    assert invoke(str(dataset), "--format", "hf-imagefolder", "--json")[0] == 2

    # 2. Out-of-bounds box
    meta.write_text(
        json.dumps(
            {
                "file_name": "a.png",
                "boxes_json": json.dumps(
                    [{"category": "x", "x1": 0, "y1": 0, "x2": 100, "y2": 10}]
                ),
            }
        )
        + "\n",
        encoding="utf-8",
    )
    assert invoke(str(dataset), "--format", "hf-imagefolder", "--json")[0] == 2

    # 3. Path traversal
    meta.write_text(json.dumps({"file_name": "../../outside.png"}) + "\n", encoding="utf-8")
    assert invoke(str(dataset), "--format", "hf-imagefolder", "--json")[0] == 2
