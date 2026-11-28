# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Run repository-wide static gates and a fixed local test slice concurrently."""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, Literal

from pydantic import JsonValue, TypeAdapter
from rich.console import Console

from datakeel.core.models import BoundaryModel

if TYPE_CHECKING:
    from collections.abc import Sequence

ROOT = Path(__file__).resolve().parents[1]
WORKERS = 4
CHECK_TIMEOUT = 60
FAST_TESTS = (
    "tests/operators/evidence",
    "tests/training",
    "tests/quality",
    "tests/scripts/test_check_fast.py",
    "tests/scripts/test_check_size.py",
    "tests/scripts/test_cross_split_benchmark.py",
)


class Check(BoundaryModel):
    """Describe one fixed local command without shell interpretation."""

    name: str
    command: tuple[str, ...]
    directory: Literal[".", "web"] = "."


class CheckResult(BoundaryModel):
    """Retain the actual command, exit status, wall time and captured diagnostics."""

    name: str
    command: tuple[str, ...]
    directory: Literal[".", "web"]
    seconds: float
    returncode: int
    output: str


class FastReport(BoundaryModel):
    """Bind all selected gate results to one measured execution."""

    seconds: float
    results: tuple[CheckResult, ...]


def _web_lint_checks() -> tuple[Check, ...]:
    package = TypeAdapter(dict[str, JsonValue]).validate_json(
        (ROOT / "web/package.json").read_text()
    )
    scripts = TypeAdapter(dict[str, str]).validate_python(package["scripts"])
    output: list[Check] = []
    for index, command in enumerate(scripts["lint"].split(" && ")):
        arguments = tuple(shlex.split(command))
        if not arguments or any(
            token in {"&&", "||", ";", "|", "&", ">", "<"} for token in arguments
        ):
            msg = "Unsupported shell syntax in web lint; update the feedback runner explicitly"
            raise ValueError(msg)
        stage = arguments[2] if arguments[:2] == ("npm", "run") else arguments[0]
        output.append(
            Check(name=f"web-lint-{index + 1}-{stage}", command=arguments, directory="web")
        )
    return tuple(sorted(output, key=lambda check: check.command[0] != "eslint"))


def checks() -> tuple[Check, ...]:
    """Run every web lint stage and start the measured longest checks first."""
    web_lint = _web_lint_checks()
    commands = (
        ("pyright", ("uv", "run", "pyright", "datakeel", "accel/python/datakeel_accel")),
        ("pytest", ("uv", "run", "pytest", "-n0", "-q", "--durations=10", *FAST_TESTS)),
        ("web-typecheck", ("npm", "--prefix", "web", "run", "typecheck")),
        ("ruff-format", ("uv", "run", "ruff", "format", "--check", ".")),
        ("ruff", ("uv", "run", "ruff", "check", ".")),
        ("size", ("uv", "run", "python", "scripts/check_size.py")),
        ("boundaries", ("uv", "run", "python", "scripts/check_boundaries.py")),
        ("schema", ("uv", "run", "python", "-m", "scripts.check_schema")),
        ("imports", ("uv", "run", "lint-imports")),
    )
    python = tuple(Check(name=name, command=command) for name, command in commands)
    return (python[0], web_lint[0], python[1], *web_lint[1:], *python[2:])


def run_check(check: Check) -> CheckResult:
    """Capture failures, missing tools and timeouts as explicit nonzero results."""
    start = perf_counter()
    environment = None
    if check.directory == "web":
        environment = {
            **os.environ,
            "PATH": str(ROOT / "web/node_modules/.bin")
            + os.pathsep
            + os.environ.get("PATH", os.defpath),
        }
    try:
        completed = subprocess.run(  # noqa: S603  # Fixed local gate catalogue; no shell.
            check.command,
            cwd=ROOT / check.directory,
            env=environment,
            capture_output=True,
            text=True,
            timeout=CHECK_TIMEOUT,
            check=False,
        )
        returncode, output = completed.returncode, completed.stdout + completed.stderr
    except OSError as error:
        returncode, output = 127, str(error)
    except subprocess.TimeoutExpired as error:
        output = "".join(
            part.decode(errors="replace") if isinstance(part, bytes) else part or ""
            for part in (error.stdout, error.stderr)
        )
        returncode = 124
        output += f"\nCommand exceeded {CHECK_TIMEOUT}s; gate failed."
    return CheckResult(
        name=check.name,
        command=check.command,
        directory=check.directory,
        seconds=perf_counter() - start,
        returncode=returncode,
        output=output,
    )


def run_checks(selected: Sequence[Check]) -> FastReport:
    """Run every selected command, retaining failures without cancelling other gates."""
    start = perf_counter()
    with ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="check-fast") as pool:
        results = tuple(pool.map(run_check, selected))
    return FastReport(seconds=perf_counter() - start, results=results)


def main() -> None:
    """Write reproducible timing evidence and fail if any feedback check failed."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("artifacts/check-fast.json"))
    args = parser.parse_args()
    report = run_checks(checks())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    console = Console()
    for result in report.results:
        status = "PASS" if result.returncode == 0 else "FAIL"
        console.print(f"{status} {result.name}: {result.seconds:.2f}s")
        if result.returncode:
            console.print(result.output, markup=False)
    console.print(f"Feedback checks: {report.seconds:.2f}s; full release gate: make check")
    raise SystemExit(any(result.returncode for result in report.results))


if __name__ == "__main__":
    main()
