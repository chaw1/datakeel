# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Summarize reviewed recheck cases without mixing people's records into machine counts."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from datakeel.cli import main

if TYPE_CHECKING:
    from collections.abc import Callable

SAMPLES = Path(__file__).resolve().parents[2] / "docs" / "samples"
FIRST = SAMPLES / "recheck-batch-1.jsonl"
SECOND = SAMPLES / "recheck-batch-2.jsonl"
THIRD = SAMPLES / "recheck-batch-3.jsonl"
REORDERED = SAMPLES / "recheck-batch-2-reordered.jsonl"
UNASSIGNED = SAMPLES / "recheck-batch-2-unassigned.jsonl"
SENTENCES = "fictional-sentences"
SHUFFLED = "fictional-reordered"
_WORDS = (
    "lighthouse keeper",
    "violet tractor",
    "sleepy cartographer",
    "copper kettles",
    "library cat",
)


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


def _recheck(
    invoke: Callable[..., tuple[int, str, str]], out: Path, after: Path, before: Path, *rest: str
) -> dict[str, Any]:
    code, _, error = invoke(
        "recheck-case", str(after), "--before", str(before), "--out", str(out), *rest
    )
    assert code in {0, 1}, error
    case: dict[str, Any] = json.loads((out / "case.json").read_text(encoding="utf-8"))
    return case


def _save(folder: Path, case: dict[str, Any]) -> None:
    (folder / "case.json").write_text(json.dumps(case, indent=2) + "\n", encoding="utf-8")


def _key(case: dict[str, Any], status: str, reason: str | None = None) -> str:
    wanted = ("leakage.exact", status, reason)
    return next(
        item["key"]
        for item in case["findings"]
        if (item["rule"], item["status"], item["reason"]) == wanted
    )


def _set(case: dict[str, Any], key: str, **values: str) -> None:
    next(item for item in case["findings"] if item["key"] == key).update(values)


def _demo(
    invoke: Callable[..., tuple[int, str, str]], root: Path
) -> tuple[list[Path], dict[str, str]]:
    """Build five fictional cases: two reviewed pairs, a conflicting repeat, a gap, a twin."""
    named = ("--dataset", SENTENCES, "--before-label")
    first = root / "v1-v2"
    case = _recheck(invoke, first, SECOND, FIRST, *named, "v1", "--after-label", "v2")
    assert case["dataset"] == SENTENCES
    keys = {
        "A": _key(case, "no_longer_present", "single_split"),
        "B": _key(case, "still_present"),
        "C": _key(case, "new"),
    }
    _set(case, keys["A"], cause="moved")
    _set(case, keys["B"], verdict="true_leak")
    _set(case, keys["C"], verdict="true_leak")
    case["review"] = {
        "coverage_before": "complete",
        "coverage_after": "complete",
        "fix_note_consistency": "consistent",
    }
    _save(first, case)
    repeat = root / "v1-v2-copy"
    shutil.copytree(first, repeat)
    _set(case, keys["C"], verdict="not_a_leak")
    _save(repeat, case)

    second = root / "v2-v3"
    case = _recheck(invoke, second, THIRD, SECOND, *named, "v2", "--after-label", "v3")
    keys["D"] = next(
        item["key"]
        for item in case["findings"]
        if item["status"] == "new" and item["key"] != keys["A"] and item["rule"] == "leakage.exact"
    )
    assert _key(case, "no_longer_present", "single_split") == keys["B"]
    assert _key(case, "no_longer_present", "content_absent") == keys["C"]
    assert "(0 of 2 recorded)" in (second / "review-checklist.md").read_text(encoding="utf-8")
    _set(case, keys["B"], cause="rewritten")
    _set(case, keys["C"], cause="unexplained")
    _set(case, keys["D"], verdict="true_leak")
    _save(second, case)

    gap = root / "v1-v2-incomplete"
    case = _recheck(invoke, gap, UNASSIGNED, FIRST, *named, "v1", "--after-label", "v2")
    _set(case, keys["B"], verdict="true_leak")
    _save(gap, case)

    twin = root / "reordered"
    _recheck(invoke, twin, REORDERED, FIRST, "--dataset", SHUFFLED)
    return [first, repeat, second, gap, twin], keys


def _summary(out: Path) -> dict[str, Any]:
    document: dict[str, Any] = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    return document


def _check_pairs(summary: dict[str, Any]) -> None:
    pairs = summary["pairs"]
    assert len(summary["imports"]) == 5
    assert sum(row["duplicate"] for row in summary["imports"]) == 1
    counted = {(pair["dataset"], pair["after_label"]): pair for pair in pairs if pair["counted"]}
    assert {name: pair["latest"] for name, pair in counted.items()} == {
        (SENTENCES, "v2"): False,
        (SENTENCES, "v3"): True,
        (SHUFFLED, None): True,
    }
    (skipped,) = [pair for pair in pairs if not pair["counted"]]
    assert skipped["comparable"] is False
    assert "current_not_fully_checked" in skipped["reasons"]
    evidence = sorted(
        (row["source"], row["check"], row["evidence_before"], row["evidence_after"])
        for row in summary["imports"]
        if row["pair"] == counted[SENTENCES, "v2"]["ref"]
    )
    assert evidence == [
        ("v1-v2", "rebuilt", "verified", "verified"),
        ("v1-v2-copy", "rebuilt", "verified", "verified"),
    ]


def _check_issues(summary: dict[str, Any], keys: dict[str, str]) -> None:
    assert {row["dataset"]: row["status"] for row in summary["datasets"]} == {
        SENTENCES: "confirmed",
        SHUFFLED: "machine_only",
    }
    issues = {(issue["dataset"], issue["key"]): issue for issue in summary["issues"]}
    assert {key for name, key in issues if name == SHUFFLED} == {keys["A"], keys["B"], keys["C"]}
    named = {label: issues[SENTENCES, key] for label, key in keys.items()}
    assert {label: (issue["verdict"], issue["now"]) for label, issue in named.items()} == {
        "A": ("unknown", "present"),
        "B": ("true_leak", "not_present"),
        "C": ("conflict", "not_present"),
        "D": ("true_leak", "present"),
    }
    history = named["C"]["observations"]
    steps = {(item["status"], item["reason"], item["cause"]) for item in history}
    assert steps == {
        ("new", None, "unknown"),
        ("no_longer_present", "content_absent", "unexplained"),
    }
    assert named["D"]["copies"] == 3


def _check_counts(summary: dict[str, Any]) -> None:
    assert summary["measured"] == {
        "issues": 7,
        "present_now": 4,
        "still_present": 2,
        "no_longer_present": 4,
        "new": 4,
        "single_split": 3,
        "content_absent": 1,
        "not_matched": 0,
        "no_longer_present_with_related_new": 0,
        "cross_rule_issues": 0,
        "copies_located": 15,
        "copies_unknown": 0,
        "multi_copy_issues": 1,
    }
    recorded = summary["recorded"]
    assert recorded["verdicts"] == {"true_leak": 2, "not_a_leak": 0, "unknown": 4, "conflict": 1}
    nothing = dict.fromkeys(("removed", "rewritten", "moved", "unexplained", "unknown"), 0)
    assert recorded["causes"] == {
        "single_split": {**nothing, "rewritten": 1, "moved": 1, "unknown": 1, "conflict": 0},
        "content_absent": {**nothing, "unexplained": 1, "conflict": 0},
        "not_matched": {**nothing, "conflict": 0},
    }
    assert recorded["coverage"] == {"complete": 2, "partial": 0, "unknown": 4, "conflict": 0}
    assert summary["uncounted"] == {
        "pairs": 1,
        "case_files": 0,
        "findings": 2,
        "verdicts_recorded": 1,
        "causes_recorded": 0,
    }


def test_reviewed_cases_merge_by_dataset_revision_and_finding(
    invoke: Callable[..., tuple[int, str, str]], tmp_path: Path
) -> None:
    """Count repeated imports once and retain conflicting judgements and open work."""
    folders, keys = _demo(invoke, tmp_path / "cases")
    out = tmp_path / "summary"

    code, output, error = invoke("recheck-summary", *map(str, folders), "--out", str(out))

    assert code == 0, error
    summary = _summary(out)
    _check_pairs(summary)
    _check_issues(summary, keys)
    _check_counts(summary)

    assert [(item["kind"], item["dataset"]) for item in summary["open_items"]] == [
        ("verdict_conflict", SENTENCES),
        ("label_conflict", SENTENCES),
        ("not_comparable", SENTENCES),
        ("unreviewed", SHUFFLED),
        ("unreviewed", SENTENCES),
        ("cause_unknown", SHUFFLED),
        ("review_unknown", SHUFFLED),
        ("review_unknown", SENTENCES),
    ]
    assert summary["open_items"][0]["refs"] == [keys["C"]]
    assert summary["open_items"][1]["refs"] == ["v2"]

    assert "a person confirmed: fictional-sentences." in output
    assert "Confirmed by a person: 2 of 7 issues in counted pairs, 1 of them" in output
    assert "Cause not known: 2 of 4 findings that stopped appearing" in output
    assert "(never recorded 1 · asked but unexplained 1 · records disagree 0)" in output
    assert "Do first: `verdict_conflict` · fictional-sentences · 1:" in output
    report = (out / "summary.md").read_text(encoding="utf-8")
    assert "## Machine observations (no person involved)" in report
    assert "| one split left (`single_split`) | 0 | 1 | 1 | 0 | 1 | 0 |" in report
    assert "fictional samples are not external evidence" in report
    for content in (report, (out / "summary.json").read_text(encoding="utf-8")):
        assert str(tmp_path) not in content
        assert not any(word in content.lower() for word in _WORDS)

    again = tmp_path / "again"
    code, _, _ = invoke("recheck-summary", *map(str, reversed(folders)), "--out", str(again))
    assert code == 0
    assert (again / "summary.json").read_bytes() == (out / "summary.json").read_bytes()


def test_invalid_records_occupied_folders_and_altered_receipts_are_reported(
    invoke: Callable[..., tuple[int, str, str]], tmp_path: Path
) -> None:
    """Reject unsafe output and distinguish invalid case edits from altered receipts."""
    folder = tmp_path / "case"
    case = _recheck(invoke, folder, SECOND, FIRST)
    occupied = tmp_path / "occupied"
    occupied.mkdir()
    (occupied / "notes.txt").write_text("keep", encoding="utf-8")

    code, _, error = invoke("recheck-summary", str(folder), "--out", str(occupied))
    assert code == 2
    assert "never overwritten" in error
    code, _, error = invoke("recheck-summary", str(folder), "--out", str(folder / "summary"))
    assert code == 2
    assert "outside the case folders" in error

    _set(case, _key(case, "still_present"), cause="removed")
    _save(folder, case)
    fresh = tmp_path / "fresh"
    code, output, error = invoke("recheck-summary", str(folder / "case.json"), "--out", str(fresh))
    assert code == 0, error
    (row,) = _summary(fresh)["imports"]
    assert (row["check"], row["pair"]) == ("case_invalid", None)
    assert row["evidence_after"] == "not_checked"
    assert any("value_error" in problem for problem in row["differs"])
    assert "Do first: `case_invalid`" in output

    _set(case, _key(case, "still_present"), cause="unknown")
    _save(folder, case)
    (folder / "receipt-after.json").write_text("{}\n", encoding="utf-8")
    altered = tmp_path / "altered"
    code, output, _ = invoke("recheck-summary", str(folder), "--out", str(altered), "--lang", "zh")
    assert code == 0
    summary = _summary(altered)
    assert summary["imports"][0]["check"] == "evidence_mismatch"
    assert summary["imports"][0]["evidence_after"] == "mismatch"
    assert [item["kind"] for item in summary["open_items"]] == ["evidence_mismatch"]
    assert summary["datasets"][0]["status"] == "incomplete"
    assert summary["measured"]["issues"] == 0
    report = (altered / "summary.md").read_text(encoding="utf-8")
    assert "## 机器观测（无人参与）" in report  # noqa: RUF001  # Chinese wording.
    assert "有经人工确认的跨划分重复的数据集：无。" in output  # noqa: RUF001  # Chinese wording.
    assert "先做：`evidence_mismatch`" in output  # noqa: RUF001  # Chinese wording.


def _checks(summary: dict[str, Any]) -> dict[str, tuple[str, list[str]]]:
    return {row["source"]: (row["check"], row["differs"]) for row in summary["imports"]}


def _statuses(summary: dict[str, Any]) -> dict[str, tuple[str, int]]:
    return {row["dataset"]: (row["status"], row["set_aside"]) for row in summary["datasets"]}


def _edited_cases(
    invoke: Callable[..., tuple[int, str, str]], tmp_path: Path
) -> tuple[list[str], str, int]:
    good, edited, emptied = tmp_path / "good", tmp_path / "edited", tmp_path / "emptied"
    case = _recheck(invoke, good, THIRD, SECOND, "--dataset", SENTENCES)
    shutil.copytree(good, edited)
    key = _key(case, "new")
    _set(case, key, verdict="true_leak", status="still_present")
    _save(edited, case)
    case = _recheck(invoke, emptied, SECOND, FIRST, "--dataset", SHUFFLED)
    deleted = len(case["findings"])
    case["findings"] = []
    case["review"] = {"coverage_before": "complete"}
    _save(emptied, case)
    folders = [str(folder) for folder in (good, edited, emptied)]
    return folders, key, deleted


def test_hand_edited_cases_are_set_aside_by_name_and_restored_from_their_receipts(
    invoke: Callable[..., tuple[int, str, str]], tmp_path: Path
) -> None:
    """One import is enough: an edited finding or a deleted list is neither counted nor clean."""
    folders, key, deleted = _edited_cases(invoke, tmp_path)
    out = tmp_path / "summary"

    code, output, error = invoke("recheck-summary", *folders, "--out", str(out))

    assert code == 0, error
    summary = _summary(out)
    assert _checks(summary) == {
        "good": ("rebuilt", []),
        "edited": ("case_edited", ["findings: 1 changed"]),
        "emptied": ("case_edited", [f"findings: {deleted} missing"]),
    }
    assert _statuses(summary) == {SENTENCES: ("machine_only", 1), SHUFFLED: ("incomplete", 1)}
    (pair,) = [item for item in summary["pairs"] if item["dataset"] == SENTENCES]
    assert (pair["counted"], pair["reasons"]) == (True, [])
    assert summary["uncounted"]["case_files"] == 2
    assert summary["uncounted"]["verdicts_recorded"] == 1
    assert [item["kind"] for item in summary["open_items"]][:2] == ["case_edited"] * 2
    assert "Set aside, not counted:" in output
    assert "`edited` · fictional-sentences · `case_edited` (findings: 1 changed)" in output
    refs = {row["source"]: row["ref"] for row in summary["imports"]}
    restored = {name: out / f"restored-{refs[name]}-case.json" for name in ("edited", "emptied")}
    names = sorted(path.name for path in restored.values())
    assert sorted(path.name for path in out.glob("restored-*")) == names
    fixed = json.loads(restored["edited"].read_text(encoding="utf-8"))
    finding = next(item for item in fixed["findings"] if item["key"] == key)
    assert (finding["status"], finding["verdict"]) == ("new", "true_leak")

    for name, path in restored.items():
        shutil.copy(path, tmp_path / name / "case.json")
    again = tmp_path / "again"
    code, _, error = invoke("recheck-summary", *folders, "--out", str(again))

    assert code == 0, error
    summary = _summary(again)
    assert {check for check, _ in _checks(summary).values()} == {"rebuilt"}
    assert _statuses(summary) == {SENTENCES: ("confirmed", 0), SHUFFLED: ("machine_only", 0)}
    shuffled = next(pair for pair in summary["pairs"] if pair["dataset"] == SHUFFLED)
    assert shuffled["coverage_before"] == "complete"
    assert not list(again.glob("restored-*"))


def test_mismatched_missing_or_hollow_receipts_set_aside_only_their_own_case(
    invoke: Callable[..., tuple[int, str, str]], tmp_path: Path
) -> None:
    """A wrong, lost or hollow receipt sets aside only its own case file."""
    first, second = tmp_path / "first", tmp_path / "second"
    case = _recheck(invoke, first, SECOND, FIRST, "--dataset", SENTENCES)
    _recheck(invoke, second, THIRD, SECOND, "--dataset", SENTENCES)
    mixed, hollow = tmp_path / "mixed", tmp_path / "hollow"
    lost, broken = tmp_path / "lost", tmp_path / "broken"
    for folder, source in ((mixed, second), (hollow, first), (lost, first), (broken, first)):
        shutil.copytree(source, folder)
    shutil.copy(first / "receipt-before.json", mixed / "receipt-before.json")
    mixed_case = json.loads((mixed / "case.json").read_text(encoding="utf-8"))
    mixed_case["before"]["receipt_sha256"] = case["before"]["receipt_sha256"]
    _save(mixed, mixed_case)
    shutil.copy(first / "receipt-before.json", hollow / "receipt-after.json")
    hollow_case = json.loads((hollow / "case.json").read_text(encoding="utf-8"))
    hollow_case["after"]["receipt_sha256"] = case["before"]["receipt_sha256"]
    _save(hollow, hollow_case)
    (lost / "receipt-before.json").unlink()
    _set(case, _key(case, "still_present"), cause="removed")
    _save(broken, case)
    folders = [str(folder) for folder in (first, mixed, hollow, lost, broken, second)]
    out = tmp_path / "summary"

    code, _, error = invoke("recheck-summary", *folders, "--out", str(out))

    assert code == 0, error
    summary = _summary(out)
    checks = {name: check for name, (check, _) in _checks(summary).items()}
    assert checks == {
        "first": "rebuilt",
        "second": "rebuilt",
        "mixed": "receipts_disagree",
        "hollow": "digest_only",
        "lost": "evidence_missing",
        "broken": "case_invalid",
    }
    evidence = {
        row["source"]: (row["evidence_before"], row["evidence_after"]) for row in summary["imports"]
    }
    assert evidence["hollow"] == ("verified", "verified")
    assert evidence["lost"] == ("missing", "verified")
    assert [pair["counted"] for pair in summary["pairs"]] == [True, True]
    assert _statuses(summary) == {SENTENCES: ("machine_only", 4)}
    kinds = [item["kind"] for item in summary["open_items"]][:4]
    assert kinds == ["case_invalid", "receipts_disagree", "evidence_missing", "digest_only"]
    assert not list(out.glob("restored-*"))
    document = (out / "summary.json").read_text(encoding="utf-8")
    assert str(tmp_path) not in document

    again = tmp_path / "again"
    code, _, _ = invoke("recheck-summary", *reversed(folders), "--out", str(again))
    assert code == 0
    assert (again / "summary.json").read_text(encoding="utf-8") == document


def test_summary_files_say_they_are_internal_and_name_a_source_build(
    invoke: Callable[..., tuple[int, str, str]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exit 0 means written, not passed; the report also names a source build."""
    monkeypatch.setattr("datakeel.cli.recheck_summary.installed_from", lambda: "source")
    folder = tmp_path / "case"
    _recheck(invoke, folder, SECOND, FIRST, "--dataset", SENTENCES)
    out = tmp_path / "summary"

    code, output, _ = invoke("recheck-summary", str(folder), "--out", str(out))

    assert code == 0
    assert "both internal; do not send either to a supplier" in output
    assert "not that any dataset passed" in output
    summary = _summary(out)
    assert (summary["audience"], summary["tool"]["installed_from"]) == ("internal", "source")
    assert "not a quality grade, an acceptance or a payment decision" in summary["notice"]
    report = (out / "summary.md").read_text(encoding="utf-8")
    version = summary["tool"]["version"]
    assert f"Summarized by Datakeel {version} (source build) from 1 case files" in report


@pytest.mark.parametrize(
    ("other", "expected"), [("unknown", "true_leak"), ("not_a_leak", "unknown")]
)
def test_duplicate_findings_keep_only_unambiguous_review_answers(
    invoke: Callable[..., tuple[int, str, str]], tmp_path: Path, other: str, expected: str
) -> None:
    """An unknown or contradictory duplicate must never replace a person's answer by order."""
    folder, out = tmp_path / "case", tmp_path / "summary"
    case = _recheck(invoke, folder, SECOND, FIRST)
    case["dataset"] = SENTENCES
    case["review"] = {"fix_note_consistency": "inconsistent", "coverage_after": "partial"}
    key = _key(case, "no_longer_present", "single_split")
    _set(case, key, verdict=other)
    original = next(item for item in case["findings"] if item["key"] == key)
    case["findings"].append({**original, "verdict": "true_leak", "cause": "moved"})
    _save(folder, case)
    code, _, error = invoke("recheck-summary", str(folder), "--out", str(out))
    assert code == 0, error
    assert _summary(out)["imports"][0]["check"] == "case_edited"
    restored = json.loads((out / "restored-I1-case.json").read_bytes())
    assert restored["dataset"] == SENTENCES
    assert restored["review"]["fix_note_consistency"] == "inconsistent"
    assert restored["review"]["coverage_after"] == "partial"
    (item,) = [item for item in restored["findings"] if item["key"] == key]
    assert (item["verdict"], item["cause"]) == (expected, "moved")
    assert len(json.loads((folder / "case.json").read_bytes())["findings"]) == 4


def test_same_named_folders_do_not_mix_restored_cases_with_unverified_ones(
    invoke: Callable[..., tuple[int, str, str]], tmp_path: Path
) -> None:
    """Identical case bytes and folder names can have different evidence beside them."""
    edited, missing = tmp_path / "a" / "case", tmp_path / "b" / "case"
    case = _recheck(invoke, edited, SECOND, FIRST)
    case["findings"] = []
    _save(edited, case)
    shutil.copytree(edited, missing)
    (missing / "receipt-after.json").unlink()
    first, again = tmp_path / "summary", tmp_path / "again"
    for directories, target in [((edited, missing), first), ((missing, edited), again)]:
        code, _, error = invoke("recheck-summary", *map(str, directories), "--out", str(target))
        assert code == 0, error
        (file,) = target.glob("restored-*-case.json")
        assert len(json.loads(file.read_bytes())["findings"]) == 3
    assert _summary(first) == _summary(again)


@pytest.mark.parametrize("field", ["splits_before", "rule", "reason", "related_keys"])
def test_inconsistent_comparison_is_never_offered_as_a_restoration(
    invoke: Callable[..., tuple[int, str, str]], tmp_path: Path, field: str
) -> None:
    """The comparison must agree with the findings even when the receipt digest matches."""
    folder, out = tmp_path / "case", tmp_path / "summary"
    case = _recheck(invoke, folder, SECOND, FIRST)
    path = folder / "receipt-after.json"
    receipt = json.loads(path.read_bytes())
    item = next(i for i in receipt["recheck"]["items"] if i["status"] == "no_longer_present")
    item[field] = {
        "splits_before": [],
        "rule": "leakage.group",
        "reason": None,
        "related_keys": ["unknown-finding"],
    }[field]
    path.write_text(json.dumps(receipt), encoding="utf-8")
    case["after"]["receipt_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    _save(folder, case)
    code, _, error = invoke("recheck-summary", str(folder), "--out", str(out))
    assert code == 0, error
    assert _summary(out)["imports"][0]["check"] == "receipts_disagree"
    assert not list(out.glob("restored-*"))


def test_older_case_and_newer_receipt_fields_preserve_manual_answers(
    invoke: Callable[..., tuple[int, str, str]], tmp_path: Path
) -> None:
    """Missing optional fields and unknown receipt additions preserve the recorded verdict."""
    folder, out = tmp_path / "case", tmp_path / "summary"
    case = _recheck(invoke, folder, SECOND, FIRST)
    del case["dataset"], case["tool"]["installed_from"], case["audience"], case["notice"]
    for item in case["findings"]:
        del item["cause"], item["related_keys"]
    _set(case, _key(case, "new"), verdict="true_leak")
    path = folder / "receipt-after.json"
    receipt = json.loads(path.read_bytes())
    del receipt["recheck"]["baseline_sample_count"]
    receipt["recheck"]["future_field"] = True
    receipt["findings"][0]["future_field"] = 3
    path.write_text(json.dumps(receipt), encoding="utf-8")
    case["after"]["receipt_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    _save(folder, case)
    code, _, error = invoke("recheck-summary", str(folder), "--out", str(out))
    assert code == 0, error
    summary = _summary(out)
    assert _checks(summary) == {"case": ("rebuilt", [])}
    assert summary["recorded"]["verdicts"]["true_leak"] == 1
    assert summary["recorded"]["causes"]["single_split"]["unknown"] == 1
    assert summary["open_items"][0]["kind"] == "dataset_unnamed"


def test_rechecking_the_same_last_revision_keeps_prior_results_historical(
    invoke: Callable[..., tuple[int, str, str]], tmp_path: Path
) -> None:
    """A final unchanged resubmission must not make older findings appear current again."""
    first, second, repeat = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    named = ("--dataset", SENTENCES)
    case = _recheck(invoke, first, SECOND, FIRST, *named)
    key = _key(case, "still_present")
    _set(case, key, verdict="true_leak")
    _save(first, case)
    _recheck(invoke, second, THIRD, SECOND, *named)
    _recheck(invoke, repeat, THIRD, THIRD, *named)
    out = tmp_path / "summary"
    code, _, error = invoke(
        "recheck-summary", str(first), str(second), str(repeat), "--out", str(out)
    )
    assert code == 0, error
    summary = _summary(out)
    (issue,) = [item for item in summary["issues"] if item["key"] == key]
    assert issue["now"] == "not_present"
    assert summary["datasets"][0]["true_leak_present_now"] == 0
    assert summary["measured"]["present_now"] == 2
