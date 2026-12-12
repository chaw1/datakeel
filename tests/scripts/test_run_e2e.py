# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise real local orchestration lifecycles without Playwright or a browser."""

from __future__ import annotations

import json
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import Mock, call

import pytest

from scripts import run_e2e
from scripts.e2e_local import HOST, available_port, child, environment, run_step, workspace
from scripts.e2e_offline import _check_socket


def test_available_port_is_bindable_and_skips_busy_socket() -> None:
    """Keep the first port busy while asking the kernel for a second available one."""
    with socket.socket() as first, socket.socket() as second:
        port = available_port()
        first.bind((HOST, port))
        first.listen()
        second.bind((HOST, available_port()))
        assert first.getsockname() != second.getsockname()


def test_workspaces_isolate_storage_and_strip_inherited_endpoints(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two simultaneous runs cannot see each other's files or inherit configured services."""
    monkeypatch.setenv("DATAKEEL_DATABASE_URL", "postgresql://unused.invalid/demo")
    monkeypatch.setenv("DATAKEEL_S3_BUCKET", "unused")
    monkeypatch.setenv("OPENAI_API_KEY", "unused")
    with workspace() as first, workspace() as second:
        env = environment(first)
        assert first != second
        assert env["DATAKEEL_DATABASE_URL"] == f"sqlite:///{first / 'data' / 'datakeel.db'}"
        assert env["DATAKEEL_HOME"] == str(first / "data")
        assert env["HOME"] == env["TMPDIR"] == str(first)
        assert "DATAKEEL_S3_BUCKET" not in env
        assert "OPENAI_API_KEY" not in env
        (first / "object").touch()
        assert not (second / "object").exists()
    assert not first.exists()
    assert not second.exists()


def test_process_group_is_reaped_after_journey_exception(tmp_path: Path) -> None:
    """Fail while a helper holds a loopback port and verify leader and helper both stop."""
    port = available_port()
    helper = (
        "import socket,time; s=socket.socket(); "
        f"s.bind(('127.0.0.1', {port})); s.listen(); "
        "print('ready',flush=True); time.sleep(60)"
    )
    launcher = "import subprocess,sys; subprocess.run([sys.executable, '-c', sys.argv[1]])"
    argv = [sys.executable, "-c", launcher, helper]
    log = tmp_path / "child.log"

    def fail_when_ready() -> None:
        deadline = time.monotonic() + 5
        while "ready" not in log.read_text():
            assert time.monotonic() < deadline, "Helper did not bind"
            time.sleep(0.02)
        message = "journey failed"
        raise RuntimeError(message)

    with (
        pytest.raises(RuntimeError, match="journey failed"),
        child(argv, tmp_path, environment(tmp_path), log) as process,
    ):
        fail_when_ready()
    assert process.returncode is not None
    with socket.socket() as probe:
        probe.bind((HOST, port))


def test_failed_and_timed_out_stages_propagate(tmp_path: Path) -> None:
    """Use an ordinary Python child to exercise both wrapper failure paths."""
    env = environment(tmp_path)
    log = tmp_path / "stage.log"
    with pytest.raises(RuntimeError, match=r"stage\.log"):
        run_step([sys.executable, "-c", "raise SystemExit(2)"], tmp_path, env, log, 5)
    with pytest.raises(subprocess.TimeoutExpired):
        run_step([sys.executable, "-c", "import time; time.sleep(60)"], tmp_path, env, log, 1)


def test_exiting_group_does_not_mask_journey_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """After a denied final signal, only check existence until the group disappears."""
    process = Mock(pid=42)
    kill = Mock(side_effect=[None, PermissionError(), PermissionError(), ProcessLookupError()])
    failure = RuntimeError("journey failed")
    monkeypatch.setattr("scripts.e2e_local.subprocess.Popen", Mock(return_value=process))
    monkeypatch.setattr("scripts.e2e_local.os.killpg", kill)
    with (
        pytest.raises(RuntimeError, match="journey failed"),
        child(["driver"], tmp_path, {}, tmp_path / "driver.log"),
    ):
        raise failure
    assert kill.call_args_list == [
        call(process.pid, signal.SIGTERM),
        call(process.pid, signal.SIGKILL),
        call(process.pid, 0),
        call(process.pid, 0),
    ]


@pytest.mark.parametrize("denied", [True, False])
def test_cleanup_fails_when_group_cannot_be_confirmed_gone(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, denied: bool
) -> None:
    """A live group or persistent access denial must preserve the original cleanup error."""
    process = Mock(pid=42)
    failure = PermissionError("final signal denied")

    def signal_group(pid: int, sig: int) -> None:
        assert pid == process.pid
        if sig == signal.SIGKILL:
            raise failure
        if sig == 0 and denied:
            raise PermissionError

    monkeypatch.setattr("scripts.e2e_local.subprocess.Popen", Mock(return_value=process))
    monkeypatch.setattr("scripts.e2e_local.os.killpg", signal_group)
    with (
        pytest.raises(PermissionError) as caught,
        child(["driver"], tmp_path, {}, tmp_path / "log"),
    ):
        pass
    assert caught.value is failure


def test_cli_default_and_explicit_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Allow a browser environment default and an explicit CLI override."""
    monkeypatch.setenv("DATAKEEL_E2E_CHROMIUM", str(tmp_path / "default"))
    default = run_e2e.parse_args([])
    assert default.chromium == tmp_path / "default"
    assert default.artifacts_root == Path("/tmp")  # noqa: S108  # User-requested report parent.
    options = run_e2e.parse_args(["--chromium", "browser", "--artifacts-root", "reports"])
    assert options.chromium == Path("browser")
    assert options.artifacts_root == Path("reports")
    with pytest.raises(SystemExit):
        run_e2e.parse_args(["--base-url", "https://unused.invalid"])


@pytest.mark.parametrize("event", ["socket.getaddrinfo", "socket.gethostbyname"])
def test_offline_policy_rejects_external_addresses_before_dns(event: str) -> None:
    """Consult only the hook itself so the negative check never sends a DNS request."""
    _check_socket(event, (HOST,))
    with pytest.raises(PermissionError, match="non-loopback"):
        _check_socket(event, ("unused.invalid",))


def test_main_persists_failure_and_removes_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Retain a diagnostic report when a setup stage fails before there is a browser."""
    created: list[Path] = []

    def fail(work: Path, artifacts: Path, chromium: Path | None) -> None:
        created.append(work)
        msg = "failed at startup"
        raise RuntimeError(msg)

    monkeypatch.setattr(run_e2e, "_run", fail)
    assert run_e2e.main(["--artifacts-root", str(tmp_path)]) == 1
    assert len(created) == 1
    assert not created[0].exists()
    report = json.loads(next(tmp_path.glob("*/report.json")).read_text())
    assert report["status"] == "failed"
    assert report["orchestratorError"] == "failed at startup"


def test_verification_rejects_incomplete_browser_report(tmp_path: Path) -> None:
    """A successful process exit alone cannot pass a suite with missing journeys."""
    (tmp_path / "report.json").write_text(json.dumps({"status": "passed", "results": []}))
    with pytest.raises(RuntimeError, match="complete passing report"):
        run_e2e._verify_report(tmp_path)  # noqa: SLF001  # Exercise the final CLI acceptance gate.


def test_verification_catches_server_errors_after_navigation(tmp_path: Path) -> None:
    """A late server response can escape browser observation after the document closes."""
    rows = [
        {"profile": profile, "id": f"J{number}", "status": "passed"}
        for number in range(1, 11)
        for profile in ("desktop", "mobile")
    ]
    report = tmp_path / "report.json"
    report.write_text(json.dumps({"status": "passed", "results": rows}))
    (tmp_path / "api.log").write_text('INFO: "GET /api/health HTTP/1.1" 503 Service Unavailable\n')
    with pytest.raises(RuntimeError, match="HTTP 5xx"):
        run_e2e._verify_report(tmp_path)  # noqa: SLF001  # Test browser/server reconciliation.
    assert len(json.loads(report.read_text())["server5xx"]) == 1


def test_cleanup_allows_driver_to_escalate_on_second_signal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Give a driver blocked closing its browser a chance to handle a second TERM."""
    monkeypatch.setattr("scripts.e2e_local.STOP_TIMEOUT", 0.1)
    program = """
import signal
from pathlib import Path
calls = 0
def close(signum, frame):
    global calls
    calls += 1
    if calls == 2:
        Path("closed").touch()
        raise SystemExit(0)
signal.signal(signal.SIGTERM, close)
print("ready", flush=True)
while True:
    signal.pause()
"""
    log = tmp_path / "driver.log"
    with child([sys.executable, "-c", program], tmp_path, environment(tmp_path), log):
        deadline = time.monotonic() + 5
        while "ready" not in log.read_text():
            assert time.monotonic() < deadline
            time.sleep(0.01)
    assert (tmp_path / "closed").exists()
