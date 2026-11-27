# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""The contract validator works offline with located text diagnostics and strict exit status."""

from __future__ import annotations

import json
import sys
from typing import TYPE_CHECKING

import pytest

from datakeel import cli
from datakeel.cli import agent
from tests.delegation.test_user_agent_overlay import write_agent
from tests.workflows.test_user_workflow_overlay import write_workflow

if TYPE_CHECKING:
    from pathlib import Path

    from datakeel.storage.database import Database


def invoke(monkeypatch: pytest.MonkeyPatch, *arguments: str) -> None:
    """Use the real entry point while making accidental database access a test failure."""

    def no_database() -> None:
        pytest.fail("Offline validation must not construct a database")

    monkeypatch.setattr(cli, "Database", no_database)
    monkeypatch.setattr(sys, "argv", ["datakeel", "agent", "validate", *arguments])
    cli.main()


@pytest.mark.parametrize("json_output", [False, True])
def test_default_validation_checks_bundled_and_user_contracts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *,
    json_output: bool,
) -> None:
    """A new home needs no database and includes user contracts alongside every bundled file."""
    monkeypatch.setenv("DATAKEEL_HOME", str(tmp_path))
    directory = tmp_path / "agents"
    directory.mkdir()
    write_agent(directory, "user-reader")
    invoke(monkeypatch, *(["--json"] if json_output else []))
    result = capsys.readouterr().out
    if json_output:
        report = json.loads(result)
        assert report["valid"]
        assert len(report["items"]) == 11
        assert {item["source"] for item in report["items"]} == {"bundled", "user"}
    else:
        assert "Checked 11 contracts: 11 valid, 0 invalid" in result


def test_invalid_contract_returns_nonzero_and_exact_file_field(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A single invalid YAML causes failure while preserving a readable location and reason."""
    path = write_agent(tmp_path, "bad", "max_turns: 5\n")
    with pytest.raises(SystemExit) as error:
        invoke(monkeypatch, "--path", str(path))
    assert error.value.code == 1
    assert f"{path}:max_turns:" in capsys.readouterr().out


@pytest.mark.parametrize("kind", ["auto", "agent", "workflow"])
def test_path_directory_auto_detection_and_explicit_kind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], kind: str
) -> None:
    """Auto accepts mixed directories while an explicit kind enforces only that schema."""
    write_agent(tmp_path, "reader")
    write_workflow(tmp_path, "example")
    arguments = ["--path", str(tmp_path), "--kind", kind, "--json"]
    if kind == "auto":
        invoke(monkeypatch, *arguments)
    else:
        with pytest.raises(SystemExit, match="1"):
            invoke(monkeypatch, *arguments)
    report = json.loads(capsys.readouterr().out)
    assert report["valid"] == (kind == "auto")
    assert len(report["items"]) == 2


def test_kind_limits_default_discovery_and_dispatch_supports_validation(
    db: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Both entry-point and command-module dispatch honor the same options."""
    monkeypatch.setenv("DATAKEEL_HOME", str(tmp_path))
    invoke(monkeypatch, "--kind", "workflow", "--json")
    report = json.loads(capsys.readouterr().out)
    assert len(report["items"]) == 4
    assert all(item["kind"] == "workflow" for item in report["items"])
    agent.dispatch(db, cli.parser().parse_args(["agent", "validate", "--kind", "agent"]))
    assert "Checked 6 contracts" in capsys.readouterr().out
