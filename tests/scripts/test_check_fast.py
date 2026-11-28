# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Feedback checks retain failures, execute every command and preserve full gate selection."""

import json
import shlex
import sys
from pathlib import Path

import pytest

from scripts import check_fast
from scripts.check_fast import Check, FastReport


def test_failed_command_does_not_cancel_other_gates_and_retains_diagnostics() -> None:
    """Real child failures, stdout and stderr survive bounded parallel supervision."""
    commands = (
        ("before", "print('first')"),
        ("failure", "import sys; print('broken', file=sys.stderr); sys.exit(7)"),
        ("after", "print('last')"),
    )
    report = check_fast.run_checks(
        [Check(name=name, command=(sys.executable, "-c", code)) for name, code in commands]
    )
    assert [result.returncode for result in report.results] == [0, 7, 0]
    assert [result.output.strip() for result in report.results] == ["first", "broken", "last"]
    assert report.seconds > 0


def test_missing_command_and_timeout_are_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    """An unavailable tool or hung gate cannot turn into a passing result."""
    missing = check_fast.run_check(Check(name="missing", command=("/no-such-tool",)))
    assert missing.returncode == 127
    monkeypatch.setattr(check_fast, "CHECK_TIMEOUT", 0.05)
    timed = check_fast.run_check(
        Check(name="timeout", command=(sys.executable, "-c", "import time; time.sleep(30)"))
    )
    assert timed.returncode == 124
    assert "gate failed" in timed.output


def test_main_writes_evidence_and_exits_nonzero_for_any_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The CLI exposes a real failure even after the report was successfully written."""
    report = check_fast.run_checks(
        [Check(name="failure", command=(sys.executable, "-c", "raise SystemExit(3)"))]
    )
    output = tmp_path / "report.json"
    monkeypatch.setattr(check_fast, "run_checks", lambda _selected: report)
    monkeypatch.setattr(sys, "argv", ["check_fast", "--output", str(output)])
    with pytest.raises(SystemExit) as stopped:
        check_fast.main()
    assert stopped.value.code == 1
    assert FastReport.model_validate_json(output.read_text()) == report


def test_catalogue_keeps_whole_repo_statics_and_fixed_non_container_slice() -> None:
    """Feedback mode cannot quietly narrow lint/type scope or select tests from Git state."""
    commands = {check.name: check.command for check in check_fast.checks()}
    assert commands["ruff"][-1] == commands["ruff-format"][-1] == "."
    assert commands["pyright"][-2:] == ("datakeel", "accel/python/datakeel_accel")
    assert {
        "size",
        "boundaries",
        "schema",
        "imports",
        "web-typecheck",
    } <= commands.keys()
    lint = json.loads(Path("web/package.json").read_text())["scripts"]["lint"]
    assert sorted(
        command for name, command in commands.items() if name.startswith("web-lint-")
    ) == (sorted(tuple(shlex.split(command)) for command in lint.split(" && ")))
    assert commands["pytest"][-len(check_fast.FAST_TESTS) :] == check_fast.FAST_TESTS
    makefile = Path("Makefile").read_text()
    assert "check-fast: check-public\n" in makefile
    assert "check: check-public check-rust check-python check-scale check-web check-licenses\n" in (
        makefile
    )


def test_web_checks_use_web_directory_and_locked_local_executables() -> None:
    """Split lint stages retain npm's working directory and local binary resolution."""
    result = check_fast.run_check(
        Check(
            name="web-context",
            command=(
                sys.executable,
                "-c",
                (
                    "import os; from pathlib import Path; print(Path.cwd().name); "
                    "print(Path(os.environ['PATH'].split(os.pathsep)[0]).name)"
                ),
            ),
            directory="web",
        )
    )
    assert result.returncode == 0
    assert result.output.splitlines() == ["web", ".bin"]


def test_unsupported_lint_shell_syntax_fails_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A future shell pipeline cannot silently drop a lint command or its failure."""
    package = tmp_path / "web/package.json"
    package.parent.mkdir()
    package.write_text(json.dumps({"scripts": {"lint": "eslint . || true"}}))
    monkeypatch.setattr(check_fast, "ROOT", tmp_path)
    with pytest.raises(ValueError, match="Unsupported shell syntax"):
        check_fast.checks()
