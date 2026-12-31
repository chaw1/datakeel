# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Recheck a resubmitted batch against an earlier receipt by content, never by row identity."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest

from datakeel.cli import main

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

_TEXT = {
    "A": "The lighthouse keeper paints tiny moons on driftwood every evening.",
    "B": "Our violet tractor hums through orchards of improbable glass pears.",
    "C": "A sleepy cartographer misplaced the river behind a bakery counter.",
}
FIRST = "A:train A:test B:train B:test C:train C:train"
SECOND = "A:train A:train B:train B:test C:train C:test"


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


def _batch(path: Path, rows: str) -> str:
    """Write rows such as ``A:train``; lowercase marks a rewritten copy, a bare letter no split."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for token in rows.split():
        letter, _, split = token.partition(":")
        text = _TEXT[letter.upper()]
        record = {"text": text if letter.isupper() else text.upper()}
        lines.append(json.dumps({**record, "split": split} if split else record))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def _receipt(
    invoke: Callable[..., tuple[int, str]], tmp_path: Path, rows: str
) -> tuple[Path, dict[str, Any]]:
    code, output = invoke(_batch(tmp_path / "first/records.jsonl", rows), "--json")
    assert code == 0
    receipt = tmp_path / "receipt-1.json"
    receipt.write_text(output, encoding="utf-8")
    document: dict[str, Any] = json.loads(output)
    return receipt, document


def _items(document: dict[str, Any], status: str) -> list[dict[str, Any]]:
    return [item for item in document["recheck"]["items"] if item["status"] == status]


def _private(output: str, tmp_path: Path) -> None:
    assert str(tmp_path) not in output
    assert not any(text in output or text.upper() in output for text in _TEXT.values())


def test_resubmitted_batch_reports_still_present_no_longer_present_and_new(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """Both batches have two pairs, yet B remains, A leaves test and C newly crosses splits."""
    receipt, first = _receipt(invoke, tmp_path, FIRST)
    assert len(first["leakage"]["pairs"]) == len(first["findings"]) == 2
    second = _batch(tmp_path / "second/records.jsonl", SECOND)
    code, output = invoke(second, "--baseline", str(receipt), "--json")
    document: dict[str, Any] = json.loads(output)
    assert code == 0
    assert len(document["leakage"]["pairs"]) == 2
    assert document["recheck"]["comparable"] is True
    assert document["recheck"]["summary"] == {
        "still_present": 1,
        "no_longer_present": 1,
        "new": 1,
        "not_comparable": 0,
    }
    (gone,) = _items(document, "no_longer_present")
    assert (gone["reason"], gone["splits_now"]) == ("single_split", ["train"])
    assert [item["id"] for item in gone["locations_now"]] == ["records.jsonl#1", "records.jsonl#2"]
    (new,) = _items(document, "new")
    assert [item["id"] for item in new["locations_now"]] == ["records.jsonl#5", "records.jsonl#6"]
    _private(output, tmp_path)

    code, report = invoke(second, "--baseline", str(receipt), "--fail-on-new", "--fail-on-leakage")
    assert code == 1
    assert "Gate: cross_split_leakage, new_findings" in report
    assert "Result: still present 1 · no longer present 1 · new 1" in report
    assert "### No longer present (1)" in report
    assert "[single_split]" in report
    section = report.split("## Compared with baseline", 1)[1].split("\n## ", 1)[0]
    assert "fixed" not in section.lower()
    _private(report, tmp_path)


def test_reordered_rows_with_the_same_identities_are_compared_by_content(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """Pairs at rows 1-2 and 3-4 in both batches hold different content and are not matched."""
    receipt, first = _receipt(invoke, tmp_path, FIRST)
    reordered = _batch(tmp_path / "second/records.jsonl", "C:train C:test B:train B:test A:train")
    code, output = invoke(reordered, "--baseline", str(receipt), "--json")
    document: dict[str, Any] = json.loads(output)
    assert code == 0
    pair_ids = {(pair["left_id"], pair["right_id"]) for pair in first["leakage"]["pairs"]}
    assert pair_ids == {
        (pair["left_id"], pair["right_id"]) for pair in document["leakage"]["pairs"]
    }
    summary = document["recheck"]["summary"]
    assert (summary["still_present"], summary["no_longer_present"], summary["new"]) == (1, 1, 1)


def test_copies_count_once_and_renamed_reordered_content_stays_present(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """Three copies form one finding; renaming the file and moving rows keeps its key."""
    receipt, first = _receipt(invoke, tmp_path, "A:train A:test A:test B:train")
    assert len(first["leakage"]["pairs"]) == 2
    (finding,) = first["findings"]
    assert len(finding["locations"]) == 3
    moved = _batch(tmp_path / "second/renamed.jsonl", "B:train A:test A:train A:test")
    code, output = invoke(moved, "--baseline", str(receipt), "--json")
    document: dict[str, Any] = json.loads(output)
    assert code == 0
    (still,) = document["recheck"]["items"]
    assert (still["status"], still["key"]) == ("still_present", finding["key"])
    assert document["recheck"]["inventory"] == "same"


def test_rewritten_copy_keeps_the_original_as_single_split_with_a_related_new_finding(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """A test copy rewritten while train keeps the original is not reported as content_absent."""
    receipt, first = _receipt(invoke, tmp_path, "A:train A:test B:train B:test")
    rewritten = _batch(tmp_path / "second/records.jsonl", "A:train a:test B:train B:test")
    code, output = invoke(rewritten, "--baseline", str(receipt), "--json")
    document: dict[str, Any] = json.loads(output)
    assert code == 0
    exact_a = next(
        item["key"] for item in first["findings"] if item["locations"][0]["id"].endswith("#1")
    )
    (gone,) = _items(document, "no_longer_present")
    (new,) = _items(document, "new")
    assert (gone["key"], gone["reason"]) == (exact_a, "single_split")
    assert new["rule"] == "leakage.text"
    assert (gone["related_keys"], new["related_keys"]) == ([new["key"]], [exact_a])

    removed = _batch(tmp_path / "third/records.jsonl", "B:train B:test")
    code, output = invoke(removed, "--baseline", str(receipt), "--json")
    (gone,) = _items(json.loads(output), "no_longer_present")
    assert (code, gone["key"], gone["reason"], gone["locations_now"]) == (
        0,
        exact_a,
        "content_absent",
        [],
    )
    assert "Not proof of a fix" in gone["next_step"]


def test_old_unassigned_or_unreadable_baselines_never_pass(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """Missing coverage or keys is not comparable; a broken receipt is an input error."""
    receipt, first = _receipt(invoke, tmp_path, FIRST)
    unassigned = _batch(tmp_path / "second/records.jsonl", "A:train A B:train B:test")
    code, output = invoke(unassigned, "--baseline", str(receipt), "--fail-on-new", "--json")
    document: dict[str, Any] = json.loads(output)
    assert code == 1
    assert document["gate_failures"] == ["recheck_not_comparable"]
    assert [reason["code"] for reason in document["recheck"]["reasons"]] == [
        "current_not_fully_checked"
    ]
    assert {item["status"] for item in document["recheck"]["items"]} == {"not_comparable"}
    code, report = invoke(unassigned, "--baseline", str(receipt))
    assert code == 0
    assert "recheck NOT COMPARABLE (not a pass" in report
    assert "Gate: PASS" not in report

    old = tmp_path / "old.json"
    old.write_text(
        json.dumps({k: v for k, v in first.items() if k not in {"findings", "checks"}}),
        encoding="utf-8",
    )
    second = _batch(tmp_path / "third/records.jsonl", SECOND)
    code, output = invoke(second, "--baseline", str(old), "--fail-on-new", "--json")
    assert code == 1
    assert json.loads(output)["recheck"]["reasons"][0]["code"] == "baseline_has_no_content_keys"

    (tmp_path / "broken.json").write_text('{"note": "' + _TEXT["A"] + '"}', encoding="utf-8")
    for arguments in (
        ("--baseline", str(tmp_path / "missing.json")),
        ("--baseline", str(tmp_path / "broken.json")),
        ("--fail-on-new",),
    ):
        code, output = invoke(second, *arguments, "--json")
        assert code == 2
        assert json.loads(output)["error"]["code"] == "audit_input_error"
        _private(output, tmp_path)


def test_damaged_receipts_cannot_pass_a_new_findings_gate(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """A key with mismatched content, duplicate identity or conflicting coverage is invalid."""
    receipt, first = _receipt(invoke, tmp_path, FIRST)
    second = _batch(tmp_path / "second/records.jsonl", SECOND)
    original, other = first["findings"]
    damaged: tuple[dict[str, object], ...] = (
        {"findings": [{**original, "key": other["key"]}]},
        {"findings": [original, original]},
        {"findings": []},
        {"leakage_status": "incomplete_splits"},
        {"inventory": {**first["inventory"], "sample_count": 0}},
    )
    for changed in damaged:
        receipt.write_text(json.dumps({**first, **changed}), encoding="utf-8")
        code, output = invoke(second, "--baseline", str(receipt), "--fail-on-new", "--json")
        assert code == 2
        assert json.loads(output)["error"]["code"] == "audit_input_error"
        assert original["key"] not in output
        _private(output, tmp_path)


def test_baseline_scope_changes_block_comparison_but_unknown_fields_do_not(
    tmp_path: Path, invoke: Callable[..., tuple[int, str]]
) -> None:
    """Ignore additive metadata but fail closed on a changed fingerprint policy."""
    receipt, first = _receipt(invoke, tmp_path, "A:train B:test")
    second = _batch(tmp_path / "second/records.jsonl", "A:train B:test")
    first["future_field"] = _TEXT["A"]
    first["checks"]["future_field"] = True
    receipt.write_text(json.dumps(first), encoding="utf-8")
    args = (second, "--baseline", str(receipt), "--fail-on-new", "--json")
    code, output = invoke(*args)
    assert code == 0
    assert json.loads(output)["recheck"]["comparable"]
    _private(output, tmp_path)
    first["checks"].update(
        fingerprint_version=2, image_threshold=4, text_threshold=2, signals=["exact"]
    )
    receipt.write_text(json.dumps(first), encoding="utf-8")
    code, output = invoke(*args)
    assert code == 1
    document = json.loads(output)
    assert document["gate_failures"] == ["recheck_not_comparable"]
    assert {reason["code"] for reason in document["recheck"]["reasons"]} == {
        "fingerprint_version_differs",
        "signals_differ",
        "image_threshold_differs",
        "text_threshold_differs",
    }
    _private(output, tmp_path)
