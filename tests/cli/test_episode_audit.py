# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Verify the offline CLI, wire evidence, capability dispatch and CI exit codes."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from datakeel.cli import main
from datakeel.core.episode_witness import EpisodeWitnessDocument
from tests.delivery.test_episode_native import write_native

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


@pytest.fixture
def run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Callable[..., tuple[int, str]]:
    """Run the public entry point with external database and settings access disabled."""
    monkeypatch.setattr("datakeel.cli.audit.Database", lambda *_: pytest.fail("Unexpected DB"))
    monkeypatch.setattr("datakeel.cli.load_config", lambda: pytest.fail("Unexpected settings"))

    def invoke(*args: str) -> tuple[int, str]:
        monkeypatch.setattr(sys, "argv", ["datakeel", "audit", *args])
        code = 0
        try:
            main()
        except SystemExit as error:
            code = int(error.code or 0)
        captured = capsys.readouterr()
        assert captured.err == ""
        return code, captured.out

    return invoke


def _sidecar(root: Path, *, reverse: bool = False, kind: str = "capture") -> tuple[str, ...]:
    episodes = [
        {
            "episode_id": identity,
            "split": split,
            "tracks": [
                {
                    "track_id": "camera",
                    "source_id": "A",
                    "clock_kind": kind,
                    "clock_domain": "T",
                    "start_tick": start,
                    "end_tick": end,
                    "ticks_per_second": "1",
                }
            ],
        }
        for identity, split, start, end in [
            ("first", "train", "0", "11"),
            ("second", "test", "10", "20"),
        ]
    ]
    version = {"dataset_id": "D", "source_version": "R"}
    payload = json.dumps(
        {
            "schema_version": "episode-shard-v1",
            **version,
            "episodes": episodes[::-1] if reverse else episodes,
        }
    ).encode()
    (root / "part.json").write_bytes(payload)
    (root / "index.json").write_text(
        json.dumps(
            {
                "schema_version": "episode-index-v1",
                **version,
                "shards": [{"path": "part.json", "sha256": hashlib.sha256(payload).hexdigest()}],
            }
        )
    )
    return (str(root), "--format", "lerobot", "--episode-sidecar", "index.json")


def test_cli_reports_both_sides_of_one_tick_and_stable_json(
    tmp_path: Path, run: Callable[..., tuple[int, str]], offline_network: None
) -> None:
    """The normal entry point preserves both original references through the CI gate."""
    args = _sidecar(tmp_path)
    assert run(*args, "--json")[0] == 0
    flags = ("--json", "--fail-on-leakage")
    code, output = run(*args, *flags)
    assert code == 1
    data = json.loads(output)
    assert data["gate_failures"] == ["cross_split_leakage"]
    assert data["overlap_count"] == 1
    assert data["coverage_complete"] is True
    doc = EpisodeWitnessDocument.read_bound(
        json.dumps(data["witness_document"]).encode(), dataset_id="D", source_version="R"
    )
    assert len(doc.witnesses) == 2
    a, b = doc.witnesses
    assert a.pair_id == b.pair_id
    assert [(w.start_tick, w.end_tick, w.ticks_per_second) for w in (a, b)] == [
        ("10", "11", "1"),
        ("10", "11", "1"),
    ]
    assert {r["episode_id"]: r["split"] for r in data["references"]} == {
        "first": "train",
        "second": "test",
    }
    assert run(*_sidecar(tmp_path, reverse=True), *flags) == (code, output)


def test_unknown_coverage_fails_requested_leakage_gate(
    tmp_path: Path, run: Callable[..., tuple[int, str]]
) -> None:
    """Logical frame timing remains visible without assigning capture-time overlap."""
    code, output = run(*_sidecar(tmp_path, kind="logical"), "--fail-on-leakage", "--json")
    result = json.loads(output)
    assert (code, result["gate_failures"]) == (1, ["leakage_check_incomplete"])
    assert result["unknown_reasons"] == {"logical_clock": 2}
    assert result["overlap_count"] == 0
    assert not result["witness_document"]["complete"]


@pytest.mark.parametrize(
    "extra",
    [
        ("--fail-under", "0"),
        ("--text-column", "body"),
        ("--max-records", "5"),
        ("--max-decoded-bytes", "16"),
        ("--format", "images"),
    ],
)
def test_incompatible_flags_return_only_an_error(
    tmp_path: Path, extra: tuple[str, ...], run: Callable[..., tuple[int, str]]
) -> None:
    """No profile-specific option is silently ignored or produces a success report."""
    path = tmp_path / "report.md"
    code, output = run(*_sidecar(tmp_path), *extra, "--json", "--report", str(path))
    assert code == 2
    assert json.loads(output)["error"]["code"] == "audit_input_error"
    assert not path.exists()


def test_tampered_index_does_not_publish_a_report(
    tmp_path: Path, run: Callable[..., tuple[int, str]]
) -> None:
    """Changing even whitespace in a bound shard invalidates the entire input."""
    args = _sidecar(tmp_path)
    (tmp_path / "part.json").write_text("{}")
    report = tmp_path / "report.md"
    code, output = run(*args, "--report", str(report), "--json")
    assert code == 2
    assert set(json.loads(output)) == {"error"}
    assert not report.exists()


def test_markdown_output_and_input_destination_collision(
    tmp_path: Path, run: Callable[..., tuple[int, str]]
) -> None:
    """A report shows the measured overlap and cannot replace its selected manifest."""
    root = tmp_path / "dataset"
    root.mkdir()
    args = _sidecar(root)
    path = tmp_path / "report.md"
    code, output = run(*args, "--report", str(path))
    assert code == 0
    assert path.read_text() == output
    assert "Cross-split overlap pairs: 1" in output
    assert "[10,11)" in output
    assert run(*args, "--report", str(root / "index.json"), "--json")[0] == 2
    assert run(*args, "--json")[0] == 0


def test_neutral_cli_starts_without_arrow(tmp_path: Path) -> None:
    """A fresh process with the optional module unavailable still produces a complete audit."""
    args = _sidecar(tmp_path)
    script = (
        "import sys\n"
        "sys.modules['pyarrow'] = None\n"
        "from datakeel.cli import main\n"
        "main()\n"
        "assert 'pyarrow.parquet' not in sys.modules"
    )
    result = subprocess.run(  # noqa: S603 — fixed interpreter, generated local fixture.
        [sys.executable, "-c", script, "audit", *args, "--json"],
        check=True,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert json.loads(result.stdout)["overlap_count"] == 1


@pytest.mark.parametrize(("version", "status"), [("v2.1", 1), ("v3.0", 0)])
def test_native_layout_flows_through_the_leakage_gate(
    tmp_path: Path, version: str, status: int, run: Callable[..., tuple[int, str]]
) -> None:
    """An adjacent shared container passes while episode-local frame ordinals stay unknown."""
    write_native(tmp_path, version)
    code, output = run(str(tmp_path), "--format", "lerobot", "--fail-on-leakage", "--json")
    report = json.loads(output)
    assert code == status
    assert report["layout"] == version
    assert report["overlap_count"] == 0
    assert report["quality"]["missing_action_rows"] == 1
    if version == "v3.0":
        assert report["adjacent_count"] == 1
        assert report["clock_coverage"] == {"container": 2}
        assert all(w["status"] == "adjacent" for w in report["witness_document"]["witnesses"])
    else:
        assert report["unknown_reasons"] == {"logical_clock": 2}


def test_native_v3_without_arrow_returns_an_install_command(
    tmp_path: Path, run: Callable[..., tuple[int, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reader failure reaches the existing exit-2 JSON error path even on a minimal install."""
    info = {
        "codebase_version": "v3.0",
        "total_episodes": 2,
        "total_frames": 4,
        "total_tasks": 1,
        "chunks_size": 1000,
        "fps": 10,
        "splits": {"train": "0:2"},
        "features": {},
        "data_path": "data/chunk-{chunk_index:03d}/file-{file_index:03d}.parquet",
    }
    (tmp_path / "meta").mkdir()
    (tmp_path / "meta/info.json").write_text(json.dumps(info))
    monkeypatch.setitem(sys.modules, "pyarrow.parquet", None)
    code, output = run(str(tmp_path), "--format", "lerobot", "--json")
    assert code == 2
    assert "pip install pyarrow" in json.loads(output)["error"]["message"]


@pytest.mark.parametrize("limit", ["episodes", "tracks", "document"])
def test_metadata_overflow_exits_two_without_replacing_previous_report(
    tmp_path: Path, run: Callable[..., tuple[int, str]], limit: str
) -> None:
    """One unit over a hard input limit produces only an error, preserving existing evidence."""
    args = _sidecar(tmp_path)
    index_path = tmp_path / "index.json"
    if limit == "document":
        with index_path.open("r+b") as index_file:
            index_file.truncate(16 * 1024 * 1024 + 1)
    else:
        shard = tmp_path / "part.json"
        data = json.loads(shard.read_bytes())
        if limit == "episodes":
            data["episodes"] = [None] * 100_001
        else:
            data["episodes"][0]["tracks"] = [{"track_id": str(i)} for i in range(17)]
        raw = json.dumps(data).encode()
        shard.write_bytes(raw)
        index = json.loads(index_path.read_bytes())
        index["shards"][0]["sha256"] = hashlib.sha256(raw).hexdigest()
        index_path.write_text(json.dumps(index))
    output_file = tmp_path / "saved.md"
    output_file.write_text("previous")
    code, output = run(*args, "--json", "--report", str(output_file))
    assert code == 2
    assert set(json.loads(output)) == {"error"}
    assert output_file.read_text() == "previous"
