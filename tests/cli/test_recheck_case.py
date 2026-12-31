# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Replay one resubmission as a case folder whose human judgements start unknown."""

from __future__ import annotations

import hashlib
import json
import re
from importlib.metadata import PackageNotFoundError
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from datakeel.cli import main
from datakeel.delivery.recheck_case import installed_from

if TYPE_CHECKING:
    from collections.abc import Callable

SAMPLES = Path(__file__).resolve().parents[2] / "docs" / "samples"
FIRST = SAMPLES / "recheck-batch-1.jsonl"
SECOND = SAMPLES / "recheck-batch-2.jsonl"
UNASSIGNED = SAMPLES / "recheck-batch-2-unassigned.jsonl"
FILES = (
    "case.json",
    "receipt-after.json",
    "receipt-before.json",
    "return-note.md",
    "review-checklist.md",
)
_WORDS = ("lighthouse keeper", "violet tractor", "sleepy cartographer")


@pytest.fixture
def invoke(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Callable[..., tuple[int, str, str]]:
    """Run one offline command and return its exit status, standard output and errors."""
    monkeypatch.setenv("DATAKEEL_DATABASE_URL", "postgresql://do-not-contact.invalid/fixture")

    def run(*args: str) -> tuple[int, str, str]:
        monkeypatch.setattr("sys.argv", ["datakeel", *args])
        code = 0
        try:
            main()
        except SystemExit as error:
            code = int(error.code or 0)
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return run


def _read(folder: Path, name: str) -> str:
    return (folder / name).read_text(encoding="utf-8")


def _case(folder: Path) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(_read(folder, "case.json"))
    return document


def _private(folder: Path, tmp_path: Path) -> None:
    for name in FILES:
        content = _read(folder, name)
        assert str(tmp_path) not in content
        assert str(SAMPLES.parent.parent) not in content
        assert not any(word in content.lower() for word in _WORDS)


def _check_notes(out: Path) -> None:
    note = _read(out, "return-note.md")
    assert "Delivery: batch 2 · compared with: batch 1" in note
    assert "**Result: still present 1 · no longer present 1 · new 1**" in note
    assert "## Please fix (2)" in note
    assert "## Please confirm (1)" in note
    assert "Now only in train: recheck-batch-2.jsonl#1 (train), recheck-batch-2.jsonl#2" in note
    assert "recheck-batch-2.jsonl#5 (train), recheck-batch-2.jsonl#6 (test)" in note
    assert re.search(r"[0-9a-f]{13}", note) is None
    checklist = _read(out, "review-checklist.md")
    assert "Do not send this file" in checklist
    assert "(0 of 3 recorded)" in checklist


def test_fixed_revision_pair_is_replayable_and_leaves_judgements_unknown(
    invoke: Callable[..., tuple[int, str, str]], tmp_path: Path
) -> None:
    """Preserve the audit result exactly and leave every human judgement open."""
    out = tmp_path / "case"
    code, output, _ = invoke(
        "recheck-case",
        str(SECOND),
        "--before",
        str(FIRST),
        "--out",
        str(out),
        "--before-label",
        "batch 1",
        "--after-label",
        "batch 2",
    )

    assert code == 0
    assert "Result: still present 1 · no longer present 1 · new 1" in output
    assert "not an acceptance: exit 0 only means both receipts were compared" in output
    assert "return-note.md: send to the supplier" in output
    assert sorted(path.name for path in out.iterdir()) == list(FILES)
    _check_notes(out)
    case = _case(out)
    assert case["comparable"] is True
    assert case["audience"] == "internal"
    assert "not that the revision is accepted" in case["notice"]
    assert case["measured"] == {
        "baseline_findings": 2,
        "current_findings": 2,
        "still_present": 1,
        "no_longer_present": 1,
        "new": 1,
        "single_split": 1,
        "content_absent": 0,
        "not_matched": 0,
        "no_longer_present_with_related_new": 0,
    }
    assert {finding["verdict"] for finding in case["findings"]} == {"unknown"}
    assert set(case["review"].values()) == {"unknown"}
    assert case["before"]["source"] == "dataset"
    assert (
        case["before"]["receipt_sha256"]
        == hashlib.sha256((out / "receipt-before.json").read_bytes()).hexdigest()
    )
    _private(out, tmp_path)

    code, replay, _ = invoke(
        "audit",
        str(SECOND),
        "--leakage-only",
        "--baseline",
        str(out / "receipt-before.json"),
        "--json",
    )
    kept = json.loads(_read(out, "receipt-after.json"))
    assert code == 0
    for field in ("findings", "inventory", "checks", "recheck"):
        assert json.loads(replay)[field] == kept[field]


def test_incomplete_resubmission_is_kept_but_refuses_any_conclusion(
    invoke: Callable[..., tuple[int, str, str]], tmp_path: Path
) -> None:
    """Record an incomplete recheck without implying an acceptance decision."""
    out = tmp_path / "case"
    code, output, _ = invoke(
        "recheck-case", str(UNASSIGNED), "--before", str(FIRST), "--out", str(out)
    )

    assert code == 1
    assert "NOT COMPARABLE" in output
    assert "exit 0 only means" not in output
    note = _read(out, "return-note.md")
    assert "neither an acceptance nor a rejection" in note
    assert "`current_not_fully_checked`" in note
    assert "Please fix" not in note
    assert "Please confirm" not in note
    assert "Nothing: the receipts are not comparable" in _read(out, "review-checklist.md")
    case = _case(out)
    assert case["comparable"] is False
    assert case["measured"] is None
    assert {finding["status"] for finding in case["findings"]} == {"not_comparable"}
    _private(out, tmp_path)


def test_earlier_receipt_with_chinese_notes_keeps_its_exact_bytes(
    invoke: Callable[..., tuple[int, str, str]], tmp_path: Path
) -> None:
    """Bind the translated checklist and the case to the supplied receipt."""
    code, receipt, _ = invoke("audit", str(FIRST), "--json")
    assert code == 0
    baseline = tmp_path / "earlier.json"
    baseline.write_text(receipt, encoding="utf-8")
    out = tmp_path / "case"

    code, output, _ = invoke(
        "recheck-case",
        str(SECOND),
        "--baseline",
        str(baseline),
        "--out",
        str(out),
        "--lang",
        "zh",
        "--before-label",
        "第一批",
        "--after-label",
        "第二批 v2",
    )

    assert code == 0
    assert "结果：仍在 1 · 这次不再出现 1 · 新出现 1" in output  # noqa: RUF001  # Chinese wording.
    note = _read(out, "return-note.md")
    assert "本次交付：第二批 v2 · 对照：第一批" in note  # noqa: RUF001  # Chinese wording.
    assert "现在只在 train" in note
    assert (out / "receipt-before.json").read_bytes() == baseline.read_bytes()
    case = _case(out)
    assert case["before"]["source"] == "receipt"
    assert case["before"]["label"] == "第一批"
    assert case["before"]["receipt_sha256"] == hashlib.sha256(baseline.read_bytes()).hexdigest()


@pytest.mark.parametrize(
    ("origin", "marker", "reproduce"),
    [
        ("package_index", "Datakeel {version}; fingerprint", "install Datakeel {version} and run"),
        ("source", "Datakeel {version} (source build); fingerprint", "ask the receiving team"),
    ],
)
def test_return_note_only_promises_options_an_index_release_has(
    invoke: Callable[..., tuple[int, str, str]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    origin: str,
    marker: str,
    reproduce: str,
) -> None:
    """A note made by a source build must not tell the supplier to use unreleased options."""
    monkeypatch.setattr("datakeel.cli.recheck_case.installed_from", lambda: origin)
    out = tmp_path / "case"

    code, _, _ = invoke("recheck-case", str(SECOND), "--before", str(FIRST), "--out", str(out))

    assert code == 0
    case = _case(out)
    assert case["tool"]["installed_from"] == origin
    version = case["tool"]["version"]
    note = _read(out, "return-note.md")
    assert marker.format(version=version) in note
    assert reproduce.format(version=version) in note
    assert ("--leakage-only --json" in note) is (origin == "package_index")


class _Installed:
    def __init__(self, direct_url: str | None) -> None:
        self.direct_url = direct_url

    def read_text(self, name: str) -> str | None:
        return self.direct_url if name == "direct_url.json" else None


def _not_installed(name: str) -> _Installed:
    raise PackageNotFoundError(name)


@pytest.mark.parametrize(
    ("found", "expected"),
    [
        (lambda _name: _Installed(None), "package_index"),
        (lambda _name: _Installed('{"url": "file:///fictional/checkout"}'), "source"),
        (_not_installed, "unknown"),
    ],
)
def test_install_origin_follows_the_direct_url_record(
    monkeypatch: pytest.MonkeyPatch, found: Callable[[str], _Installed], expected: str
) -> None:
    """Only an install without a direct URL record counts as coming from a package index."""
    monkeypatch.setattr("datakeel.delivery.recheck_case.distribution", found)

    assert installed_from() == expected


def test_unsafe_output_folders_and_path_labels_are_refused_before_auditing(
    invoke: Callable[..., tuple[int, str, str]], tmp_path: Path
) -> None:
    """Keep existing files and dataset folders untouched on invalid input."""
    occupied = tmp_path / "occupied"
    occupied.mkdir()
    (occupied / "notes.txt").write_text("keep", encoding="utf-8")
    delivery = tmp_path / "delivery"
    delivery.mkdir()
    (delivery / "records.jsonl").write_bytes(SECOND.read_bytes())
    earlier = ("--before", str(FIRST))

    code, _, error = invoke("recheck-case", str(SECOND), *earlier, "--out", str(occupied))
    assert code == 2
    assert "never overwritten" in error
    assert [path.name for path in occupied.iterdir()] == ["notes.txt"]

    code, _, error = invoke(
        "recheck-case", str(delivery), *earlier, "--out", str(delivery / "case")
    )
    assert code == 2
    assert "outside the dataset" in error
    assert not (delivery / "case").exists()

    fresh = tmp_path / "fresh"
    code, _, error = invoke(
        "recheck-case", str(SECOND), *earlier, "--out", str(fresh), "--after-label", str(fresh)
    )
    assert code == 2
    assert "not a local path" in error
    assert str(tmp_path) not in error
    assert not fresh.exists()

    code, _, _ = invoke("recheck-case", str(SECOND), "--out", str(fresh))
    assert code == 2


def test_receipt_without_content_keys_is_preserved_but_cannot_support_a_verdict(
    invoke: Callable[..., tuple[int, str, str]], tmp_path: Path
) -> None:
    """An older baseline can be traced in summaries without ever counting its findings."""
    baseline, folder, out = tmp_path / "v1.json", tmp_path / "case", tmp_path / "summary"
    code, raw, _ = invoke("audit", str(FIRST), "--json")
    assert code == 0
    old = json.loads(raw)
    for name in ("inventory", "checks", "findings"):
        del old[name]
    baseline.write_text(json.dumps(old), encoding="utf-8")
    code, _, error = invoke(
        "recheck-case", str(SECOND), "--baseline", str(baseline), "--out", str(folder)
    )
    assert code == 1, error
    case = _case(folder)
    assert case["inventory"] == "unknown"
    assert case["before"]["sample_count"] is None
    assert case["reasons"][0]["code"] == "baseline_has_no_content_keys"
    assert "baseline_has_no_content_keys" in _read(folder, "return-note.md")
    assert (folder / "receipt-before.json").read_bytes() == baseline.read_bytes()
    case["findings"][0]["verdict"] = "true_leak"
    (folder / "case.json").write_text(json.dumps(case), encoding="utf-8")
    code, _, error = invoke("recheck-summary", str(folder), "--out", str(out))
    assert code == 0, error
    summary = json.loads(_read(out, "summary.json"))
    assert summary["imports"][0]["check"] == "rebuilt"
    assert summary["pairs"][0]["before_revision"] == "receipt:" + case["before"]["receipt_sha256"]
    assert summary["pairs"][0]["counted"] is False
    assert summary["datasets"][0]["status"] == "no_conclusion"
    assert summary["recorded"]["verdicts"]["true_leak"] == 0
    assert summary["uncounted"]["verdicts_recorded"] == 1


def test_unreadable_inputs_never_create_output_or_show_the_input_path(
    invoke: Callable[..., tuple[int, str, str]], tmp_path: Path
) -> None:
    """Missing cases and missing baselines produce a short diagnostic without their paths."""
    missing, out = tmp_path / "missing", tmp_path / "out"
    for args in [
        ("recheck-case", str(SECOND), "--baseline", str(missing)),
        ("recheck-summary", str(missing)),
        ("recheck-case", str(SECOND), "--before", str(FIRST), "--dataset", str(missing)),
    ]:
        code, _, error = invoke(*args, "--out", str(out))
        assert code == 2
        assert str(tmp_path) not in error
        assert not out.exists()


@pytest.mark.parametrize("name", ["../missing.json", "bad\x00name.json", "link.json"])
def test_summary_never_follows_receipt_references_outside_the_case(
    invoke: Callable[..., tuple[int, str, str]], tmp_path: Path, name: str
) -> None:
    """A malformed name or an external symlink sets aside just that case."""
    folder, out = tmp_path / "case", tmp_path / "out"
    code, _, error = invoke(
        "recheck-case", str(SECOND), "--before", str(FIRST), "--out", str(folder)
    )
    assert code == 0, error
    case = _case(folder)
    if name == "link.json":
        other = tmp_path / "elsewhere.json"
        other.write_bytes((folder / "receipt-before.json").read_bytes())
        (folder / name).symlink_to(other)
    case["before"]["receipt"] = name
    (folder / "case.json").write_text(json.dumps(case), encoding="utf-8")
    code, _, error = invoke("recheck-summary", str(folder), "--out", str(out))
    assert code == 0, error
    summary = json.loads(_read(out, "summary.json"))
    assert summary["imports"][0]["check"] == "evidence_missing"
    assert summary["imports"][0]["evidence_before"] == "invalid_reference"


@pytest.mark.parametrize("field", ["dataset", "label"])
def test_manual_path_labels_are_never_copied_into_summary_files(
    invoke: Callable[..., tuple[int, str, str]], tmp_path: Path, field: str
) -> None:
    """Human edits must respect the same privacy limits as the original command arguments."""
    folder, out = tmp_path / "case", tmp_path / "out"
    code, _, error = invoke(
        "recheck-case", str(SECOND), "--before", str(FIRST), "--out", str(folder)
    )
    assert code == 0, error
    case = _case(folder)
    target = case if field == "dataset" else case["before"]
    target[field] = str(tmp_path / "private-reference")
    (folder / "case.json").write_text(json.dumps(case), encoding="utf-8")
    code, output, error = invoke("recheck-summary", str(folder), "--out", str(out))
    assert code == 0, error
    assert "private-reference" not in output
    assert str(tmp_path) not in _read(out, "summary.md")
    summary = _read(out, "summary.json")
    assert str(tmp_path) not in summary
    assert json.loads(summary)["imports"][0]["check"] == "case_invalid"
