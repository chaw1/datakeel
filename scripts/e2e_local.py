# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Isolate subprocesses, storage and loopback HTTP for the browser smoke suite."""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager, suppress
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
HTTP_OK = 200
STOP_TIMEOUT = 8


@contextmanager
def workspace() -> Generator[Path]:
    """Provide a new private working directory for one run, including on failure."""
    with tempfile.TemporaryDirectory(prefix="datakeel-e2e-state-", dir="/tmp") as directory:
        yield Path(directory).resolve()


def environment(work: Path) -> dict[str, str]:
    """Build a fresh local environment without inheriting application or provider settings."""
    return {
        "PATH": os.environ.get("PATH", os.defpath),
        "LANG": "en_US.UTF-8",
        "HOME": str(work),
        "TMPDIR": str(work),
        "DATAKEEL_HOME": str(work / "data"),
        "DATAKEEL_DATABASE_URL": f"sqlite:///{work / 'data' / 'datakeel.db'}",
        "DATAKEEL_ACCEL": "off",
        "PYTHONPATH": str(ROOT),
        "PYTHONDONTWRITEBYTECODE": "1",
        "AWS_EC2_METADATA_DISABLED": "true",
        "UV_OFFLINE": "1",
        "NO_COLOR": "1",
    }


def fixture_home() -> Path:
    """Require the private SQLite and object directory before adding any browser fixtures."""
    directory = Path.cwd() / "data"
    if (
        not Path.cwd().name.startswith("datakeel-e2e-state-")
        or os.environ.get("DATAKEEL_HOME") != str(directory)
        or os.environ.get("DATAKEEL_DATABASE_URL") != f"sqlite:///{directory / 'datakeel.db'}"
        or os.environ.get("DATAKEEL_S3_BUCKET")
    ):
        msg = "Run fixture generation through scripts/run_e2e.py in its isolated workspace"
        raise ValueError(msg)
    return directory


def available_port() -> int:
    """Ask the kernel for an unused TCP port on the IPv4 loopback interface."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


def _signal_group(pid: int, sig: signal.Signals) -> None:
    with suppress(ProcessLookupError):
        os.killpg(pid, sig)


def _group_disappeared(pid: int) -> bool:
    # On macOS the last helper can briefly yield EPERM as it exits. Probe with
    # signal zero so a recycled group ID never receives another cleanup signal.
    for delay in (0, 0.002, 0.008, 0.02, 0.05, 0.1):
        if delay:
            time.sleep(delay)
        try:
            os.killpg(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            continue
        return False
    return False


def _stop(process: subprocess.Popen[bytes]) -> None:
    # Playwright launches Chromium in its own group. A second TERM asks a driver
    # stuck in graceful close to force-kill that browser tree before we stop Node.
    for timeout in (STOP_TIMEOUT, 2):
        _signal_group(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=timeout)
            break
        except subprocess.TimeoutExpired:
            continue
    else:
        _signal_group(process.pid, signal.SIGKILL)
        process.wait()
    # The leader may have exited before a subprocess in the same group.
    try:
        _signal_group(process.pid, signal.SIGKILL)
    except PermissionError:
        if not _group_disappeared(process.pid):
            raise


@contextmanager
def child(
    argv: Sequence[str],
    work: Path,
    env: dict[str, str],
    log: Path,
) -> Generator[subprocess.Popen[bytes]]:
    """Capture output and reap this process group even on timeout or interruption."""
    with log.open("wb") as stream:
        process = subprocess.Popen(  # noqa: S603  # Local commands, no shell.
            argv,
            cwd=work,
            env=env,
            stdout=stream,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            yield process
        finally:
            _stop(process)


def run_step(argv: Sequence[str], work: Path, env: dict[str, str], log: Path, timeout: int) -> None:
    """Run one bounded stage and surface its log if it exits unsuccessfully."""
    with child(argv, work, env, log) as process:
        if process.wait(timeout=timeout) != 0:
            msg = f"Stage failed ({log.name}); see {log}"
            raise RuntimeError(msg)


def wait_ready(port: int, api: subprocess.Popen[bytes], dataset_id: str, timeout: float) -> None:
    """Require a healthy live child serving the dataset generated for this particular run."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if api.poll() is not None:
            msg = "Datakeel API exited before readiness; see api.log"
            raise RuntimeError(msg)
        conn = HTTPConnection(HOST, port, timeout=1)
        try:
            conn.request("GET", "/api/health")
            health = conn.getresponse()
            if health.status == HTTP_OK and json.load(health) == {"status": "ok"}:
                conn.request("GET", "/api/datasets")
                datasets = conn.getresponse()
                if datasets.status == HTTP_OK and any(
                    item["id"] == dataset_id for item in json.load(datasets)
                ):
                    conn.request("GET", "/")
                    index = conn.getresponse()
                    if (
                        index.status == HTTP_OK
                        and index.read() == (ROOT / "datakeel/web_dist/index.html").read_bytes()
                    ):
                        return
                    msg = "The API is serving a different frontend than this checkout"
                    raise RuntimeError(msg)
        except (OSError, HTTPException):
            pass
        finally:
            conn.close()
        time.sleep(0.1)
    msg = f"Timed out waiting for the isolated API on port {port}; see api.log"
    raise TimeoutError(msg)


def python_module(name: str, *args: str) -> list[str]:
    """Run a repository module using this interpreter with the offline socket policy."""
    return [sys.executable, "-m", "scripts.e2e_offline", name, *args]
