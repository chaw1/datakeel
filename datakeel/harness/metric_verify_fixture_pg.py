# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Start an isolated native PostgreSQL cluster with a private Unix socket."""

from __future__ import annotations

import os
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import URL

if TYPE_CHECKING:
    from collections.abc import Generator


class PostgresUnavailableError(ValueError):
    """The host cannot start a disposable PostgreSQL cluster."""


def postgres_binary_directory() -> Path:
    """Locate a matched set of local server binaries without opening a connection."""
    if os.geteuid() == 0:
        msg = "The private PostgreSQL fixture requires an unprivileged local account"
        raise PostgresUnavailableError(msg)
    executable = shutil.which("initdb")
    paths = [Path(executable).parent] if executable else []
    # Distribution server packages need not add their versioned bin directory to PATH.
    paths.extend(sorted(Path("/usr/lib/postgresql").glob("*/bin"), reverse=True))
    paths.extend(sorted(Path("/opt/homebrew/opt").glob("postgresql*/bin"), reverse=True))
    for path in paths:
        if all(os.access(path / name, os.X_OK) for name in ("initdb", "pg_ctl", "postgres")):
            return path
    msg = "Local initdb, pg_ctl and postgres are required for the private PostgreSQL fixture"
    raise PostgresUnavailableError(msg)


def _run(command: list[str]) -> None:
    # The fixed PostgreSQL binaries receive argv directly and inherit no database settings.
    try:
        subprocess.run(  # noqa: S603 -- only the local server tools resolved above.
            command,
            env={"LC_ALL": "C", "PATH": os.defpath},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=35,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        msg = f"Private PostgreSQL fixture could not run {Path(command[0]).name}"
        raise ValueError(msg) from exc


@contextmanager
def postgres_urls(directory: Path) -> Generator[tuple[URL, URL]]:
    """Yield scratch writer and SELECT-only reader URLs for a freshly initialized cluster."""
    binaries = postgres_binary_directory()
    data = directory / "pgdata"
    _run(
        [
            str(binaries / "initdb"),
            "-D",
            str(data),
            "-U",
            "metric_writer",
            "--no-locale",
            "--encoding=UTF8",
            "--auth-local=trust",
            "--auth-host=reject",
            "--no-sync",
        ]
    )
    # Use a config file instead of pg_ctl's shell-interpreted -o option.
    location = str(directory).replace("\\", "\\\\").replace("'", "''")
    with (data / "postgresql.auto.conf").open("a", encoding="utf-8") as file:
        file.write(
            f"\nlisten_addresses = ''\nunix_socket_directories = '{location}'\n"
            "port = 5432\nunix_socket_permissions = 0700\ntimezone = 'UTC'\n"
        )
    control = [str(binaries / "pg_ctl"), "-D", str(data), "-w", "-t", "25"]
    try:
        _run([*control, "-l", str(directory / "postgres.log"), "start"])
        writer = URL.create(
            "postgresql+pg8000",
            username="metric_writer",
            database="postgres",
            query={"unix_sock": str(directory / ".s.PGSQL.5432")},
        )
        yield writer, writer.set(username="metric_reader")
    finally:
        if (data / "postmaster.pid").exists():
            _run([*control, "-m", "immediate", "stop"])
