# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Audit real generated media/manifests through the CLI, native engines and isolated SQLite."""

from __future__ import annotations

import importlib
import importlib.util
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
    document: dict[str, list[dict[str, object]]] = {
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
        assert result.quality is not None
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


requires_arrow = pytest.mark.skipif(
    importlib.util.find_spec("pyarrow") is None, reason="requires user-installed PyArrow"
)


def _write_parquet(path: Path, data: dict[str, list[object]]) -> None:
    arrow = importlib.import_module("pyarrow")
    parquet = importlib.import_module("pyarrow.parquet")
    # Give null strings their declared type even when every value in one shard is absent.
    fields = {
        name: arrow.array(values, type=arrow.string() if name != "unused" else arrow.binary())
        for name, values in data.items()
    }
    parquet.write_table(arrow.table(fields), path)


@requires_arrow
@pytest.mark.parametrize("content", ["text", "path"])
def test_real_parquet_shards_match_jsonl_native_audit(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]], content: str, offline_network: None
) -> None:
    """Compare all scores, split coverage, direct pairs and gates across equivalent sources."""
    jsonl_rows: dict[str, str] = {}
    for shard, partition, label in (("b", "test", None), ("a", "train", "样例")):
        value = f"{shard}.png" if content == "path" else "重复样本 ☕"
        if content == "path":
            _image(tmp_path, value)
        record = {content: value, "split": partition, "label": label, "group": "共同分组"}
        jsonl_rows[shard] = json.dumps(record)
        _write_parquet(
            tmp_path / f"{shard}.parquet",
            {
                "body": [value],
                "fold": [partition],
                "tag": [label],
                "group": ["共同分组"],
                "unused": [bytes(65536)],
            },
        )
    reference = tmp_path / "reference.jsonl"
    reference.write_text("\n".join(jsonl_rows[name] for name in sorted(jsonl_rows)))
    common = ("--json", "--fail-on-leakage", "--format")
    flags = (f"--{content}-column", "body", "--split-column", "fold", "--label-column", "tag")
    limits = ("--max-records", "2", "--max-decoded-bytes", "128")
    args = (str(tmp_path), *common, "parquet", *flags, *limits)
    code, output = invoke(*args)
    assert code == 1
    assert invoke(*args) == (code, output)
    ref_code, ref_output = invoke(str(reference), *common, "jsonl")
    assert ref_code == code
    report = _document(output)
    assert report["format"] == "parquet"
    assert report["splits"] == {"train": 1, "test": 1}
    assert report["gate_failures"] == ["cross_split_leakage"]
    expected_kinds = {"exact", "group", "image"} if content == "path" else {"exact", "group"}
    assert {p["kind"] for p in report["leakage"]["pairs"]} == expected_kinds
    # Convert only the two source coordinates. The native evidence and gates must match.
    coordinates = {"a.parquet#1": "reference.jsonl#1", "b.parquet#1": "reference.jsonl#2"}
    for pair in report["leakage"]["pairs"]:
        for key in ("left_id", "right_id"):
            pair[key] = coordinates.get(pair[key], pair[key])
    for finding in report["findings"]:
        for location in finding["locations"]:
            location["id"] = coordinates.get(location["id"], location["id"])
    expected = _document(ref_output)
    for result in (report, expected):
        del result["format"], result["leakage"]["version_id"]
    assert report == expected


@requires_arrow
def test_real_parquet_record_limit_and_multibyte_payload_fail_without_report(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """A footer over the default cap and one byte beyond a selected limit both fail closed."""
    path = tmp_path / "input.parquet"
    report = tmp_path / "audit.md"
    args = (str(path), "--json", "--format", "parquet", "--report", str(report))
    _write_parquet(path, {"text": ["x"] * 10001})
    code, output = invoke(*args)
    assert code == 2
    assert set(_document(output)) == {"error"}
    assert not report.exists()
    _write_parquet(path, {"text": ["红"], "label": ["é"]})
    code, output = invoke(*args, "--max-decoded-bytes", "4")
    assert code == 2
    assert set(_document(output)) == {"error"}
    assert not report.exists()
    assert invoke(*args, "--max-decoded-bytes", "5")[0] == 0
    assert report.is_file()


@requires_arrow
def test_real_parquet_missing_split_fails_leakage_gate(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """Keep an unassigned row in the denominator even with train and test represented."""
    path = tmp_path / "input.parquet"
    _write_parquet(path, {"text": ["alpha", "bravo", "charlie"], "split": ["train", "test", None]})
    code, output = invoke(str(path), "--format", "parquet", "--json", "--fail-on-leakage")
    assert code == 1
    result = _document(output)
    assert result["leakage_status"] == "incomplete_splits"
    assert result["unassigned_count"] == 1
    assert result["gate_failures"] == ["leakage_check_incomplete"]


@requires_arrow
@pytest.mark.parametrize(
    "names",
    [
        ["a.png", "./a.png"],
        ["../outside.png"],
        ["/outside.png"],
        ["linked.png"],
        ["links/a.png"],
        ["https://example.invalid/a.png"],
        ["s3://example-bucket/a.png"],
    ],
)
def test_real_parquet_rejects_duplicate_or_unsafe_references(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]], names: list[str], offline_network: None
) -> None:
    """Path columns use the same confined, no-follow file opens as native image manifests."""
    dataset = tmp_path / "dataset"
    _image(dataset, "a.png")
    outside = _image(tmp_path, "outside.png")
    (dataset / "linked.png").symlink_to(outside)
    (dataset / "links").symlink_to(tmp_path, target_is_directory=True)
    path = dataset / "input.parquet"
    _write_parquet(path, {"path": list(names)})
    code, output = invoke(str(path), "--format", "parquet", "--json")
    assert code == 2
    assert set(_document(output)) == {"error"}
    if len(names) == 2:
        assert "more than once" in _document(output)["error"]["message"]


def test_parquet_rejects_linked_targets_and_remote_locations(
    tmp_path: Path,
    invoke: Callable[..., tuple[int, str]],
    offline_network: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Decline unsafe target spelling, linked targets, linked parents and directory shards."""
    monkeypatch.setattr(
        "datakeel.delivery.audit_parquet._load_reader",
        lambda: pytest.fail("Invalid targets must be rejected before opening Parquet"),
    )
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    path = dataset / "input.parquet"
    path.touch()
    (dataset / "linked.parquet").symlink_to(path)
    linked = tmp_path / "alias"
    linked.symlink_to(dataset, target_is_directory=True)
    for target in (
        dataset,
        dataset / "linked.parquet",
        linked,
        linked / path.name,
        "hf://datasets/sample",
        "https://example.invalid/a.parquet",
        "//host/data",
    ):
        code, output = invoke(str(target), "--format", "parquet", "--json")
        assert code == 2
        assert _document(output)["error"]["code"] == "audit_input_error"


def test_missing_arrow_only_blocks_parquet_audits(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real CLI reaches native scoring for JSONL with the optional adapter unavailable."""
    imports: list[str] = []
    original = importlib.import_module

    def without_arrow(name: str, package: str | None = None) -> object:
        if name.startswith("pyarrow"):
            imports.append(name)
            raise ModuleNotFoundError(name)
        return original(name, package)

    monkeypatch.setattr(importlib, "import_module", without_arrow)
    jsonl = tmp_path / "data.jsonl"
    jsonl.write_text('{"text":"local sample"}')
    assert invoke(str(jsonl), "--json")[0] == 0
    assert not imports
    path = tmp_path / "input.parquet"
    path.touch()
    code, output = invoke(str(path), "--json", "--format", "parquet")
    assert code == 2
    assert imports
    assert "pip install pyarrow" in _document(output)["error"]["message"]


@requires_arrow
def test_corrupt_checksummed_page_in_last_shard_aborts_whole_audit(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """A changed data byte in an otherwise readable shard cannot produce a partial report."""
    arrow = importlib.import_module("pyarrow")
    parquet = importlib.import_module("pyarrow.parquet")
    _write_parquet(tmp_path / "a.parquet", {"text": ["first shard"]})
    last = tmp_path / "b.parquet"
    marker = "data page with checksum"
    parquet.write_table(
        arrow.table({"text": [marker]}),
        last,
        write_page_checksum=True,
        write_statistics=False,
        use_dictionary=False,
        compression="NONE",
    )
    payload = last.read_bytes()
    assert payload.count(marker.encode()) == 1
    last.write_bytes(payload.replace(marker.encode(), marker.upper().encode()))
    report = tmp_path / "result.md"
    code, output = invoke(str(tmp_path), "--format", "parquet", "--json", "--report", str(report))
    assert code == 2
    assert set(_document(output)) == {"error"}
    assert not report.exists()
