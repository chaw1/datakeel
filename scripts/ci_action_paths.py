# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Keep the GitHub Action's report and receipt from replacing its own inputs.

The CLI writes Markdown to a run-private file, so its dataset guard never sees ``report-path``.
The runner applies the same rule before Datakeel runs and again just before writing back.
Like the other runner modules this is standard library only and runs on Python 3.9+.
"""

from __future__ import annotations

import unicodedata
from contextlib import ExitStack
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING

from scripts.ci_action_summary import parse_receipt

if TYPE_CHECKING:
    from scripts.ci_action_github import JsonItem
    from scripts.ci_action_runner import ActionConfig

_REPORT_HEADINGS = (
    b"# Dataset audit\n\nFormat: ",
    b"# LeRobot episode audit\n\nDataset: ",
    b"# Datakeel delivery reconcile (",
    b"# Datakeel audit failed (exit ",
    b"# Datakeel reconcile failed (exit ",
    b"# Datakeel audit (PASS)\n\n- No Markdown report",
)
# Larger files are never parsed to decide whether they are an earlier receipt; they are kept.
_RECEIPT_LIMIT = 64 * 1024 * 1024


def _portable_path(path: Path) -> Path:
    """Compare missing paths conservatively across case and Unicode normalization variants."""
    return Path(unicodedata.normalize("NFC", str(path.resolve())).casefold())


def _same_file(first: Path, second: Path) -> bool:
    if first.exists() and second.exists():
        return first.samefile(second)
    return _portable_path(first) == _portable_path(second)


def _within(target: Path, root: Path) -> bool:
    """Return whether an existing file lies under the input directory through any links."""
    return root.is_dir() and any(parent.samefile(root) for parent in target.resolve().parents)


def _is_receipt(data: dict[str, JsonItem]) -> bool:
    """Require a recognizable receipt structure, not a lone error or gate_failures field."""
    if isinstance(data.get("gate_failures"), list):
        return {"quality", "splits", "leakage"} <= data.keys() or {
            "witness_document",
            "overlap_count",
            "episode_count",
        } <= data.keys()
    if isinstance(data.get("passed"), bool):
        nested = data.get("reconciliation")
        report = nested if isinstance(nested, dict) else data
        return isinstance(report.get("categories"), list) and "release_id" in report
    error = data.get("error")
    if isinstance(error, dict):
        return (
            set(data) == {"error"}
            and error.get("code") in ("audit_input_error", "action_error")
            and isinstance(error.get("message"), str)
        )
    return set(data) == {"error", "reason"} and error in ("invalid_delivery", "invalid_attestation")


def _earlier_output(path: Path) -> bool:
    """Recognize a report or receipt that a previous Datakeel run left at ``path``."""
    with path.open("rb") as stream:
        head = stream.read(64)
        if head.startswith(_REPORT_HEADINGS):
            return True
        if not head.startswith(b"{") or path.stat().st_size > _RECEIPT_LIMIT:
            return False
        data = parse_receipt(head + stream.read(_RECEIPT_LIMIT))
    return data is not None and _is_receipt(data)


def _inputs(config: ActionConfig) -> list[Path]:
    target = Path(config.path)
    sources = [Path(name) for name in (config.baseline, config.attestation, config.trust) if name]
    if config.mode == "reconcile":
        # Relative manifests in archives live in the CLI's private extraction directory.
        if target.is_dir() or Path(config.manifest).is_absolute():
            sources.append(target / config.manifest)
    elif config.episode_sidecar:
        sources.append(target / config.episode_sidecar)
    if config.mode == "audit" and target.is_file():
        # The manifest may refer to media or labels anywhere under its parent directory.
        sources.append(target.parent)
    return [target, *sources]


def _check_output(name: str, destination: Path, sources: list[Path]) -> None:
    if "\n" in str(destination) or "\r" in str(destination):
        message = f"Input '{name}' must fit on one line"
        raise ValueError(message)
    if destination.is_symlink() or (destination.exists() and not destination.is_file()):
        message = f"Input '{name}' must name a regular file, not a symlink or directory"
        raise ValueError(message)
    for source in sources:
        if _same_file(destination, source) or (
            destination.is_file()
            and _within(destination, source)
            and not _earlier_output(destination)
        ):
            message = (
                f"Input '{name}' would overwrite {destination}, which belongs to the input "
                f"'{source}'; write reports outside the dataset and its input files"
            )
            raise ValueError(message)


def check_destinations(config: ActionConfig) -> None:
    """Refuse shared destinations and outputs that would replace a file this run reads."""
    report, receipt = _portable_path(config.report_path), _portable_path(config.json_path)
    if (
        _same_file(config.report_path, config.json_path)
        or report in receipt.parents
        or receipt in report.parents
    ):
        message = "Inputs 'report-path' and 'json-path' must name different files"
        raise ValueError(message)
    sources = _inputs(config)
    _check_output("report-path", config.report_path, sources)
    _check_output("json-path", config.json_path, sources)


def publish_reports(config: ActionConfig, markdown: str, receipt: str) -> None:
    """Stage both reports, then replace each file without truncating any linked source."""
    staged: list[tuple[Path, Path]] = []
    with ExitStack() as cleanup:
        for target, body in ((config.report_path, markdown), (config.json_path, receipt)):
            target.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
                temporary = Path(stream.name)
                cleanup.callback(temporary.unlink, missing_ok=True)
                stream.write(body.encode("utf-8"))
            staged.append((temporary, target))
        check_destinations(config)
        for temporary, target in staged:
            temporary.replace(target)
