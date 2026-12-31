# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""First-run audit reports: located annotation errors, grouped findings and leakage-only mode."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest
from PIL import Image

from datakeel.cli import main

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


@pytest.fixture
def invoke(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Callable[..., tuple[int, str]]:
    """Run the offline audit command and return its exit status and standard output."""
    monkeypatch.setenv("DATAKEEL_DATABASE_URL", "postgresql://do-not-contact.invalid/fixture")

    def run(*args: str) -> tuple[int, str]:
        monkeypatch.setattr("sys.argv", ["datakeel", "audit", *args])
        code = 0
        try:
            main()
        except SystemExit as error:
            code = int(error.code or 0)
        return code, capsys.readouterr().out

    return run


def _image(root: Path, name: str, color: str = "red") -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (48, 48), color).save(path)


def _error(output: str) -> str:
    document: dict[str, Any] = json.loads(output)
    return str(document["error"]["message"])


def test_coco_audit_lists_every_invalid_annotation_with_its_location(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """All bad boxes and references are named by manifest, annotation and image in one run."""
    _image(tmp_path, "train/a.png")
    boxes = (
        (7, 1, [40, 40, 20, 20]),
        (8, 1, [1, 1, 5, 5]),
        (9, 1, [3, 3, 0, 4]),
        (10, 5, [1, 1, 2, 2]),
    )
    (tmp_path / "coco.json").write_text(
        json.dumps(
            {
                "images": [{"id": 1, "file_name": "train/a.png", "width": 48, "height": 48}],
                "categories": [{"id": 1, "name": "box"}],
                "annotations": [
                    {"id": ident, "image_id": 1, "category_id": category, "bbox": bbox}
                    for ident, category, bbox in boxes
                ],
            }
        )
    )
    code, output = invoke(str(tmp_path / "coco.json"), "--json")
    message = _error(output)
    assert code == 2
    assert message.startswith("3 invalid COCO annotations:")
    assert "coco.json: annotation 7 on train/a.png: bbox [40, 40, 20, 20] in a 48x48 image" in (
        message
    )
    assert "coco.json: annotation 9 on train/a.png" in message
    assert "coco.json: annotation 10 references an unknown image or category" in message
    assert "annotation 8 " not in message


def test_yolo_audit_names_each_label_file_and_line(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """Invalid rows across splits are reported together with their label file and line number."""
    _image(tmp_path, "images/train/a.png")
    _image(tmp_path, "images/val/b.png", "blue")
    for split, name, rows in (
        ("train", "a", "0 0.5 0.5 0.5 0.5\n3 0.5 0.5 0.5 0.5\n"),
        ("val", "b", "0 0.9 0.9 1 1\n"),
    ):
        (tmp_path / "labels" / split).mkdir(parents=True)
        (tmp_path / "labels" / split / f"{name}.txt").write_text(rows)
    manifest = tmp_path / "data.yaml"
    manifest.write_text("path: .\ntrain: images/train\nval: images/val\nnames:\n  0: object\n")
    code, output = invoke(str(manifest), "--json")
    message = _error(output)
    assert code == 2
    assert message.startswith("2 invalid YOLO label rows:")
    assert "- labels/train/a.txt, line 2: YOLO class or normalized coordinates" in message
    assert "- labels/val/b.txt, line 1: Detection boxes must have positive area" in message


def test_markdown_report_groups_issues_by_code_and_keeps_full_detail_in_json(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """Repeated findings appear once per code with bounded examples; JSON keeps every issue."""
    for index in range(5):
        (tmp_path / f"broken-{index}.png").write_bytes(b"not an image")
    report = tmp_path / "report.md"
    code, output = invoke(str(tmp_path), "--json", "--report", str(report))
    markdown = report.read_text(encoding="utf-8")
    unreadable = [
        issue
        for issue in json.loads(output)["quality"]["issues"]
        if issue["code"] == "image_unreadable"
    ]
    assert code == 0
    assert len(unreadable) == 5
    assert "| `image_unreadable` | error | 5 |" in markdown
    assert "### `image_unreadable` (error, 5)" in markdown
    assert markdown.count("could not process the file") == 3
    assert "- ... 2 more in the JSON report (`--json`)" in markdown


def test_leakage_only_matches_full_leakage_gate_without_quality_scoring(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """The explicit leakage-only mode reports the same pairs and gate but no quality score."""
    _image(tmp_path, "train/a.png")
    _image(tmp_path, "test/copy.png")
    _image(tmp_path, "val/other.png", "blue")
    report = tmp_path / "report.md"
    full_code, full = invoke(str(tmp_path), "--json", "--fail-on-leakage")
    code, output = invoke(
        str(tmp_path), "--json", "--fail-on-leakage", "--leakage-only", "--report", str(report)
    )
    expected, result = json.loads(full), json.loads(output)
    assert (code, full_code) == (1, 1)
    assert result["quality"] is None
    for key in ("pairs", "checked_signals", "sample_count"):
        assert result["leakage"][key] == expected["leakage"][key]
    assert result["gate_failures"] == expected["gate_failures"] == ["cross_split_leakage"]
    markdown = report.read_text(encoding="utf-8")
    assert "Quality: not assessed (--leakage-only)" in markdown
    assert "Issues by code" not in markdown
    for extra in (("--fail-under", "50"), ("--format", "lerobot")):
        code, output = invoke(str(tmp_path), "--json", "--leakage-only", *extra)
        assert code == 2
        assert "--leakage-only" in _error(output)


def test_report_preserves_inputs_and_replaces_only_prior_reports_in_dataset(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """Reject collisions with the manifest, a referenced sample, or a baseline and its links."""
    folder = tmp_path / "data"
    _image(folder, "train/a.png")
    _image(folder, "test/b.png")
    manifest = folder / "records.jsonl"
    manifest.write_text('{"path":"train/a.png"}\n{"path":"test/b.png"}\n')
    code, output = invoke(str(manifest), "--json")
    assert code == 0
    receipt = tmp_path / "before.json"
    receipt.write_text(output)
    link = tmp_path / "link.md"
    link.symlink_to(receipt)
    hard_link = tmp_path / "same.md"
    hard_link.hardlink_to(receipt)
    args = (str(manifest), "--json", "--baseline", str(receipt), "--report")
    for target in (manifest, folder / "train/a.png", receipt, link, hard_link):
        before = target.read_bytes()
        code, output = invoke(*args, str(target))
        assert code == 2
        assert "--report" in _error(output)
        assert target.read_bytes() == before
    report = folder / "result.md"
    assert invoke(*args, str(report))[0] == 0
    assert invoke(*args, str(report))[0] == 0
    assert "## Compared with baseline" in report.read_text()


def test_receipt_and_report_preserve_literal_sample_names(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """Terminal emoji expansion must never alter filenames in receipts or displayed evidence."""
    name = "train/:smile:.png"
    _image(tmp_path, name)
    _image(tmp_path, "test/b.png")
    code, output = invoke(str(tmp_path), "--json")
    assert code == 0
    finding = json.loads(output)["findings"][0]
    assert name in {item["id"] for item in finding["locations"]}
    assert name in invoke(str(tmp_path))[1]


def test_leakage_only_reports_all_undecodable_samples(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """Do not silently omit broken assigned images when the quality operator is skipped."""
    for split in ("train", "test"):
        (tmp_path / split).mkdir()
        (tmp_path / split / "broken.png").write_bytes(b"not an image")
    code, output = invoke(str(tmp_path), "--json", "--leakage-only")
    assert code == 2
    message = _error(output)
    assert "2 samples could not be fingerprinted" in message
    assert "train/broken.png" in message
    assert "test/broken.png" in message
    assert str(tmp_path) not in message
