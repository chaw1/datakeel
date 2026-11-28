# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Audit real generated media/manifests through the CLI, native engines and isolated SQLite."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest
from PIL import Image
from sqlalchemy import func, select

from datakeel.cli import main
from datakeel.dataset_store.rows import DatasetRow, VersionRow
from datakeel.delivery.audit import audit_dataset
from datakeel.delivery.audit_models import AuditRequest
from datakeel.delivery.audit_paths import open_source
from datakeel.persistence import Database, migrate

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


@pytest.fixture
def invoke(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Callable[..., tuple[int, str]]:
    """Keep CI audits independent of broken configured stores, routing and provider settings."""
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


def _image(root: Path, name: str, color: str = "red") -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (48, 48), color).save(path)
    return path


def _document(output: str) -> dict[str, Any]:  # Assert the external JSON report vocabulary.
    return json.loads(output)


def test_image_audit_detects_real_cross_split_duplicates_and_is_deterministic(
    tmp_path: Path,
    invoke: Callable[..., tuple[int, str]],
) -> None:
    """Both native exact-content and perceptual signals survive the one-command import path."""
    _image(tmp_path, "train/a.png")
    _image(tmp_path, "test/duplicate.png")
    args = (str(tmp_path), "--json", "--fail-on-leakage")
    code, output = invoke(*args)
    result = _document(output)
    assert code == 1
    assert result["splits"] == {"test": 1, "train": 1}
    assert result["leakage_status"] == "checked"
    assert {pair["kind"] for pair in result["leakage"]["pairs"]} == {"exact", "image"}
    assert result["gate_failures"] == ["cross_split_leakage"]
    assert invoke(*args) == (code, output)
    assert str(tmp_path) not in output


def test_distinct_uniform_images_do_not_produce_false_leakage(
    tmp_path: Path,
    invoke: Callable[..., tuple[int, str]],
) -> None:
    """Confirm equal dHashes with the native low-texture color rule."""
    _image(tmp_path, "train/red.png", "red")
    _image(tmp_path, "val/blue.png", "blue")
    code, output = invoke(str(tmp_path), "--json", "--fail-on-leakage")
    assert code == 0
    assert _document(output)["leakage"]["pairs"] == []


def test_corrupt_image_reduces_measured_quality_and_fails_score_gate(
    tmp_path: Path,
    invoke: Callable[..., tuple[int, str]],
) -> None:
    """Image decoding failures stay in the denominator and carry actionable native observations."""
    (tmp_path / "broken.png").write_bytes(b"not an image")
    code, output = invoke(str(tmp_path), "--json", "--fail-under", "80")
    result = _document(output)
    assert code == 1
    assert result["quality"]["total"] < 80
    assert result["gate_failures"] == ["score_below_threshold"]
    assert any(issue["code"] == "image_unreadable" for issue in result["quality"]["issues"])


@pytest.mark.parametrize("format_name", ["jsonl", "csv"])
def test_record_manifests_preserve_splits_and_find_text_leakage(
    tmp_path: Path,
    invoke: Callable[..., tuple[int, str]],
    format_name: str,
) -> None:
    """Import each manifest row as an individual Datakeel sample."""
    path = tmp_path / f"records.{format_name}"
    text = "A concrete training example repeated across declared partitions."
    if format_name == "jsonl":
        path.write_text(
            "\n".join(
                json.dumps({"text": text, "split": split, "label": "example"})
                for split in ("train", "test")
            )
        )
    else:
        path.write_text(f"text,split,label\n{text},train,example\n{text},test,example\n")
    code, output = invoke(str(path), "--json", "--fail-on-leakage")
    result = _document(output)
    assert code == 1
    assert result["format"] == format_name
    assert result["quality"]["file_count"] == 2
    assert result["quality"]["dimensions"]["annotation"]["score"] == 100
    assert result["leakage"]["pairs"][0]["kind"] == "exact"
    assert text not in output


def test_jsonl_image_paths_and_groups_use_native_leakage_engine(
    tmp_path: Path,
    invoke: Callable[..., tuple[int, str]],
) -> None:
    """Explicit split and group declarations override directory inference for referenced media."""
    _image(tmp_path, "a.png", "red")
    _image(tmp_path, "b.png", "blue")
    manifest = tmp_path / "data.jsonl"
    manifest.write_text(
        "\n".join(
            json.dumps({"path": name, "split": split, "group": "subject-a"})
            for name, split in (("a.png", "train"), ("b.png", "test"))
        )
    )
    code, output = invoke(str(manifest), "--json", "--fail-on-leakage")
    assert code == 1
    assert {pair["kind"] for pair in _document(output)["leakage"]["pairs"]} == {"group"}


def test_coco_import_validates_real_boxes_and_counts_annotations(
    tmp_path: Path,
    invoke: Callable[..., tuple[int, str]],
) -> None:
    """COCO categories, geometry and file references go through Datakeel's actual importer."""
    _image(tmp_path, "train/a.png")
    manifest = tmp_path / "coco.json"
    document = {
        "images": [{"id": 1, "file_name": "train/a.png", "width": 48, "height": 48}],
        "categories": [{"id": 1, "name": "box"}],
        "annotations": [{"id": 1, "image_id": 1, "category_id": 1, "bbox": [1, 2, 10, 20]}],
    }
    manifest.write_text(json.dumps(document))
    code, output = invoke(str(manifest), "--json")
    assert code == 0
    assert _document(output)["quality"]["dimensions"]["annotation"]["score"] == 100
    document["annotations"][0]["bbox"] = [1, 2, 100, 200]
    manifest.write_text(json.dumps(document))
    assert invoke(str(manifest), "--json")[0] == 2


def test_yolo_yaml_import_uses_native_coordinate_validation(
    tmp_path: Path,
    invoke: Callable[..., tuple[int, str]],
) -> None:
    """A standard YOLO YAML and images/labels layout imports without training dependencies."""
    _image(tmp_path, "images/train/a.png")
    _image(tmp_path, "images/val/b.png", "blue")
    for split, name in (("train", "a"), ("val", "b")):
        labels = tmp_path / "labels" / split
        labels.mkdir(parents=True)
        (labels / f"{name}.txt").write_text("0 0.5 0.5 0.5 0.5\n")
    manifest = tmp_path / "data.yaml"
    manifest.write_text("path: .\ntrain: images/train\nval: images/val\nnames:\n  0: object\n")
    code, output = invoke(str(manifest), "--json", "--fail-on-leakage")
    assert code == 0
    assert _document(output)["quality"]["dimensions"]["annotation"]["score"] == 100
    (tmp_path / "labels/train/a.txt").write_text("0 0.9 0.9 1 1\n")
    assert invoke(str(manifest), "--json")[0] == 2


@pytest.mark.parametrize("link_directory", [False, True])
def test_symlink_escape_is_rejected_without_reading_external_data(
    tmp_path: Path,
    invoke: Callable[..., tuple[int, str]],
    *,
    link_directory: bool,
) -> None:
    """Reject file and directory symlinks before auto-detection or image decoding."""
    outside = tmp_path / "outside"
    _image(outside, "secret.png")
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    (dataset / ("linked" if link_directory else "linked.png")).symlink_to(
        outside if link_directory else outside / "secret.png",
        target_is_directory=link_directory,
    )
    code, output = invoke(str(dataset), "--json")
    assert code == 2
    assert "symlink" in _document(output)["error"]["message"]


@pytest.mark.parametrize("reference", ["../outside.png", "/outside.png"])
def test_manifest_path_traversal_is_rejected(
    tmp_path: Path,
    invoke: Callable[..., tuple[int, str]],
    reference: str,
) -> None:
    """Manifest references must remain inside the supplied manifest's parent directory."""
    path = tmp_path / "data.jsonl"
    path.write_text(json.dumps({"path": reference}))
    code, output = invoke(str(path), "--json")
    assert code == 2
    assert "inside the audit root" in _document(output)["error"]["message"]


def test_secure_open_rechecks_directory_links_after_scan(tmp_path: Path) -> None:
    """The descriptor-relative reader rejects a link even if enumeration has already completed."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("must not read")
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    (dataset / "swapped").symlink_to(outside, target_is_directory=True)
    with (
        pytest.raises(OSError, match=r"directory|symbolic link"),
        open_source(dataset, "swapped/secret.txt"),
    ):
        pytest.fail("A replaced directory component must never be followed")


def test_single_split_is_explicit_and_fail_on_leakage_requires_coverage(
    tmp_path: Path,
    invoke: Callable[..., tuple[int, str]],
) -> None:
    """An unchecked cross-split condition cannot masquerade as a passing CI leakage gate."""
    _image(tmp_path, "a.png")
    code, output = invoke(str(tmp_path), "--json", "--fail-on-leakage")
    result = _document(output)
    assert code == 1
    assert result["unassigned_count"] == 1
    assert result["gate_failures"] == ["leakage_check_incomplete"]


def test_markdown_report_and_invalid_input_exit_codes(
    tmp_path: Path,
    invoke: Callable[..., tuple[int, str]],
) -> None:
    """Markdown remains readable and JSON errors stay machine-parseable with exit 2."""
    dataset = tmp_path / "dataset"
    _image(dataset, "a.png")
    report = tmp_path / "report.md"
    code, output = invoke(str(dataset), "--report", str(report))
    assert code == 0
    assert output == report.read_text()
    assert "# Dataset audit" in output
    assert "Quality:" in output
    for args in (
        (str(tmp_path / "missing"),),
        (str(dataset), "--fail-under", "nan"),
        (str(dataset), "--fail-under", "101"),
    ):
        code, output = invoke(*args, "--json")
        assert code == 2
        assert _document(output)["error"]["code"] == "audit_input_error"


def test_audit_import_publishes_actual_dataset_and_version_in_private_store(tmp_path: Path) -> None:
    """Quality orchestration publishes through the native dataset adapter, not a placeholder."""
    source = tmp_path / "source"
    _image(source, "train/a.png")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    db = Database(f"sqlite:///{tmp_path / 'audit.db'}")
    try:
        migrate(db)
        result = audit_dataset(db, AuditRequest(path=source), workspace)
        with db.session() as session:
            assert session.scalar(select(func.count()).select_from(DatasetRow)) == 1
            version = session.scalar(select(VersionRow))
            assert version is not None
            assert version.manifest[0]["id"] == "train/a.png"
            assert "image_quality" in version.manifest[0]["metadata"]
        assert result.quality.file_count == 1
    finally:
        db.engine.dispose()


def test_coco_standard_annotations_directory_resolves_dataset_root_images(
    tmp_path: Path,
    invoke: Callable[..., tuple[int, str]],
) -> None:
    """Standard COCO places annotations and image directories beside each other."""
    _image(tmp_path, "train/a.png")
    annotation_dir = tmp_path / "annotations"
    annotation_dir.mkdir()
    (annotation_dir / "instances_train.json").write_text(
        json.dumps(
            {
                "images": [{"id": 1, "file_name": "train/a.png", "width": 48, "height": 48}],
                "categories": [],
                "annotations": [],
            }
        )
    )
    code, output = invoke(str(tmp_path), "--json")
    assert code == 0
    assert _document(output)["splits"] == {"train": 1}


def test_normalized_text_similarity_detects_nonidentical_cross_split_leakage(
    tmp_path: Path,
    invoke: Callable[..., tuple[int, str]],
) -> None:
    """Near-text matching reuses normalization and confirmation rather than only byte equality."""
    path = tmp_path / "data.jsonl"
    path.write_text(
        "\n".join(
            json.dumps({"text": text, "split": split})
            for text, split in (
                ("Hello world", "train"),
                ("HELLO, WORLD!", "test"),
            )
        )
    )
    code, output = invoke(str(path), "--json", "--fail-on-leakage")
    assert code == 1
    assert {pair["kind"] for pair in _document(output)["leakage"]["pairs"]} == {"text"}


def test_selected_manifest_rejects_linked_media_references(
    tmp_path: Path,
    invoke: Callable[..., tuple[int, str]],
) -> None:
    """Manifest-only auditing still rechecks referenced files against the symlink boundary."""
    outside = tmp_path / "outside"
    secret = _image(outside, "secret.png")
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    (dataset / "linked.png").symlink_to(secret)
    manifest = dataset / "data.jsonl"
    manifest.write_text(json.dumps({"path": "linked.png", "split": "train"}))
    assert invoke(str(manifest), "--json")[0] == 2


def test_fail_under_includes_the_exact_threshold(
    tmp_path: Path,
    invoke: Callable[..., tuple[int, str]],
) -> None:
    """A score equal to the requested floor passes the gate."""
    manifest = tmp_path / "data.jsonl"
    manifest.write_text(json.dumps({"text": "A complete, unique sample with ordinary text."}))
    code, output = invoke(str(manifest), "--json", "--fail-under", "100")
    assert code == 0
    assert _document(output)["quality"]["total"] == 100
