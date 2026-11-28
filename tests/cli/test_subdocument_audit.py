# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise exact selectors, offline dispatch and incomplete results through the CLI."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from datakeel import cli
from datakeel.core.subdocument_models import SubdocumentReport

if TYPE_CHECKING:
    from pathlib import Path


def _args(path: Path, ledger: Path) -> list[str]:
    return [
        "training-subdocument-audit",
        "--source",
        "declared",
        str(path),
        "--ledger",
        str(ledger),
    ]


def test_standalone_command_uses_only_selected_files_and_writes_a_verified_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run the actual entry point with unusable business settings and an unselected sibling."""
    monkeypatch.setenv("DATAKEEL_DATABASE_URL", "invalid-business-store")
    monkeypatch.setenv("DATAKEEL_MODEL_ROUTING_FILE", str(tmp_path / "missing.yaml"))
    home = tmp_path / "business-home"
    monkeypatch.setenv("DATAKEEL_HOME", str(home))
    text = "The calibration bench uses an amber glass reference plate."
    row = json.dumps({"text": text}) + "\n"
    paths = [tmp_path / name for name in ("left.jsonl", "right file.jsonl", "ignored.jsonl")]
    for path in paths:
        path.write_text(row, encoding="utf-8")
    ledger = tmp_path / "overlap.jsonl"
    result = subprocess.run(  # noqa: S603  # Local interpreter and generated fixture paths.
        [
            sys.executable,
            "-m",
            "datakeel.cli",
            *_args(paths[0], ledger),
            "--source",
            "other",
            str(paths[1]),
            "--profile",
            "strict-v1",
            "--group-sample-limit",
            "0",
        ],
        capture_output=True,
        check=True,
        text=True,
        timeout=30,
    )
    report = SubdocumentReport.model_validate_json(result.stdout)
    assert report.complete
    assert report.counts.duplicate_occurrences == 2
    assert report.counts.cross_source_pairs == 1
    assert report.request.group_sample_limit == 0
    assert report.counts.ledger_sha256 == hashlib.sha256(ledger.read_bytes()).hexdigest()
    assert ledger.stat().st_size > 0
    assert not home.exists()


def test_incomplete_cli_preserves_status_before_any_database_discovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A malformed final record still produces a machine-readable incomplete report."""
    path = tmp_path / "source.jsonl"
    path.write_bytes(b'{"text":"valid words for a local observation"}\n{\n')
    ledger = tmp_path / "evidence.jsonl"
    for forbidden in ("Database", "load_config", "configure_logging", "get_settings"):
        monkeypatch.setattr(cli, forbidden, lambda: pytest.fail("offline dispatch reached setup"))
    monkeypatch.setattr(sys, "argv", ["datakeel", *_args(path, ledger)])
    with pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 2
    assert not SubdocumentReport.model_validate_json(capsys.readouterr().out).complete
    assert ledger.is_file()


@pytest.mark.parametrize("case", ["source_alias", "duplicate_id", "invalid_limit", "missing_file"])
def test_invalid_cli_input_preserves_source_and_previous_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], case: str
) -> None:
    """Invalid selectors or budgets fail before the destination is changed."""
    path = tmp_path / "source.jsonl"
    previous = tmp_path / "previous.jsonl"
    original = b'{"text":"A sole source record."}\n'
    path.write_bytes(original)
    previous.write_bytes(b"previous evidence\n")
    args = _args(path, previous)
    if case == "source_alias":
        alias = tmp_path / "alias.jsonl"
        alias.hardlink_to(path)
        args[-1] = str(alias)
    elif case == "duplicate_id":
        sibling = tmp_path / "sibling.jsonl"
        sibling.write_bytes(original)
        args.extend(["--source", "declared", str(sibling)])
    elif case == "invalid_limit":
        args.extend(["--min-unit-chars", "-1"])
    else:
        args[3] = str(tmp_path / "missing.jsonl")
    monkeypatch.setattr(sys, "argv", ["datakeel", *args])
    with pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 2
    output = capsys.readouterr()
    assert output.err.strip()
    assert not output.out
    assert path.read_bytes() == original
    assert previous.read_bytes() == b"previous evidence\n"
