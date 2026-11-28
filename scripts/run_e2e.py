# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Seed an isolated local Datakeel and exercise its shipped frontend in Chromium."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

# Also support direct execution from the checkout without an editable scripts package.
if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.e2e_local import (
    HOST,
    ROOT,
    available_port,
    child,
    environment,
    python_module,
    run_step,
    wait_ready,
    workspace,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from types import FrameType

STARTUP_TIMEOUT = 90
SEED_TIMEOUT = 300
BROWSER_TIMEOUT = 900


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Read CLI options without installing dependencies or starting a server."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--artifacts-root",
        type=Path,
        default=Path("/tmp"),  # noqa: S108  # mkdtemp creates a private unique child.
        help="Parent directory outside the checkout for a new report directory (default: /tmp)",
    )
    parser.add_argument(
        "--chromium",
        type=Path,
        default=os.environ.get("DATAKEEL_E2E_CHROMIUM"),
        help="Local browser executable (default: auto-discover or DATAKEEL_E2E_CHROMIUM)",
    )
    return parser.parse_args(argv)


def _interrupt(_signum: int, _frame: FrameType | None) -> None:
    raise KeyboardInterrupt


def _driver(work: Path, chromium: Path | None) -> tuple[str, dict[str, str]]:
    env = environment(work)
    node = shutil.which("node")
    spec = importlib.util.find_spec("playwright")
    if spec and spec.origin:
        driver = Path(spec.origin).parent / "driver"
        env["DATAKEEL_E2E_PYTHON_DRIVER"] = str(driver / "package")
        node = node or str(driver / "node")
    if not node or not Path(node).is_file():
        msg = "Node.js or the installed Python Playwright driver is required"
        raise FileNotFoundError(msg)
    npm = shutil.which("npm")
    if npm:
        result = subprocess.run(  # noqa: S603  # Only query installed local npm metadata.
            [npm, "root", "--global", "--offline"],
            env=env,
            cwd=work,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if result.returncode == 0:
            env["DATAKEEL_E2E_GLOBAL_MODULES"] = result.stdout.strip()
    cache = (
        Path.home() / "Library" / "Caches"
        if sys.platform == "darwin"
        else Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    )
    env["PLAYWRIGHT_BROWSERS_PATH"] = os.environ.get(
        "PLAYWRIGHT_BROWSERS_PATH",
        str(cache / "ms-playwright"),
    )
    if chromium is not None:
        env["DATAKEEL_E2E_CHROMIUM"] = str(chromium.expanduser().resolve(strict=True))
    return node, env


def _artifacts(parent: Path) -> Path:
    root = parent.expanduser().resolve()
    if root.is_relative_to(ROOT):
        msg = "Choose an artifacts directory outside the checkout"
        raise ValueError(msg)
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="datakeel-e2e-report-", dir=root))


def _seed(work: Path, env: dict[str, str], artifacts: Path) -> str:
    demo_log = artifacts / "demo.log"
    run_step(python_module("datakeel.cli", "demo", "--once"), work, env, demo_log, SEED_TIMEOUT)
    summary = json.loads(demo_log.read_text().splitlines()[-1])
    if summary["state"] != "COMPLETED":
        msg = "Demo pipeline did not complete"
        raise RuntimeError(msg)
    for module in ("e2e_review_seed", "e2e_operations_seed"):
        run_step(python_module(f"scripts.{module}"), work, env, artifacts / f"{module}.log", 120)
    return str(summary["dataset_id"])


def _run(work: Path, artifacts: Path, chromium: Path | None) -> None:
    node, driver_env = _driver(work, chromium)
    env = environment(work)
    dataset_id = _seed(work, env, artifacts)
    port = available_port()
    command = python_module("datakeel.cli", "api", "--host", HOST, "--port", str(port))
    with child(command, work, env, artifacts / "api.log") as api:
        wait_ready(port, api, dataset_id, STARTUP_TIMEOUT)
        suite = [
            node,
            str(ROOT / "web/e2e/run.mjs"),
            f"http://{HOST}:{port}",
            dataset_id,
            str(artifacts),
        ]
        run_step(suite, work, driver_env, artifacts / "browser.log", BROWSER_TIMEOUT)


def _verify_report(artifacts: Path) -> None:
    path = artifacts / "report.json"
    report = json.loads(path.read_text())
    expected = {
        (profile, f"J{number}") for profile in ("desktop", "mobile") for number in range(1, 11)
    }
    passed = {(row["profile"], row["id"]) for row in report["results"] if row["status"] == "passed"}
    if (
        report["status"] != "passed"
        or passed != expected
        or len(report["results"]) != len(expected)
    ):
        msg = "Browser exited without a complete passing report for both viewports"
        raise RuntimeError(msg)
    # A navigation can cancel a request before Chromium observes the eventual response.
    with (artifacts / "api.log").open() as stream:
        server_errors = [line.strip() for line in stream if re.search(r'HTTP/[^"]+" 5\d\d\b', line)]
    report["server5xx"] = server_errors
    report["bundleSourceHash"] = (ROOT / "datakeel/web_dist/.source-hash").read_text().strip()
    path.write_text(json.dumps(report, indent=2) + "\n")
    if server_errors:
        msg = "The local API logged HTTP 5xx responses; see server5xx in report.json"
        raise RuntimeError(msg)


def main(argv: Sequence[str] | None = None) -> int:
    """Run every journey and keep only diagnostics outside the checkout."""
    args = parse_args(argv)
    artifacts = _artifacts(args.artifacts_root)
    report = artifacts / "report.json"
    print(f"Artifacts: {artifacts}", flush=True)  # noqa: T201  # CLI result location.
    previous = signal.signal(signal.SIGTERM, _interrupt)
    try:
        with workspace() as work:
            _run(work, artifacts, args.chromium)
        _verify_report(artifacts)
    except (
        RuntimeError,
        OSError,
        ValueError,
        subprocess.SubprocessError,
        KeyboardInterrupt,
    ) as exc:
        data = json.loads(report.read_text()) if report.is_file() else {"results": []}
        data.update(status="failed", orchestratorError=str(exc) or type(exc).__name__)
        report.write_text(json.dumps(data, indent=2) + "\n")
        print(f"E2E failed: {exc!s}\nReport: {report}", file=sys.stderr)  # noqa: T201
        return 1
    finally:
        signal.signal(signal.SIGTERM, previous)
    print((artifacts / "browser.log").read_text(), end="")  # noqa: T201  # Show per-journey times.
    print(f"Report: {report}")  # noqa: T201
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
