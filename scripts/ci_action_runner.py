# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Stdlib runner invoked by the root composite GitHub Action (action.yml).

action.yml runs this file by path with the job's ``python3``, so it must run on Python 3.9+.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from scripts.ci_action_github import JsonItem

if __name__ == "__main__":
    # Started by path from the caller's workspace, Python put this file's folder first on
    # sys.path. Use this Action checkout instead, so the helpers below never resolve to the
    # caller's own ``scripts`` package.
    sys.path[0] = str(Path(__file__).resolve().parents[1])

from scripts.ci_action_github import post_pr_comment
from scripts.ci_action_paths import check_destinations, publish_reports
from scripts.ci_action_summary import (
    NOT_COMPARABLE_WARNING,
    exit_status,
    parse_receipt,
    recheck_state,
    unsupported_note,
    with_cli_note,
)

_VERSION_RE = re.compile(r"^[A-Za-z0-9._+-]+$")
_VALID_MODES = frozenset({"audit", "reconcile"})
_VALID_SOURCES = frozenset({"pypi", "local"})
# Exit statuses for which the CLI has finished the audit and written its own report.
_COMPLETED_AUDIT = frozenset({0, 1})
_REVIEW_SOURCE = "declared by the sender at publication; version and split counts checked"
_VALID_FORMATS = frozenset(
    (
        "auto",
        "images",
        "coco",
        "yolo",
        "jsonl",
        "csv",
        "parquet",
        "lerobot",
        "fiftyone",
        "hf-imagefolder",
    )
)


@dataclass(frozen=True)
class ActionConfig:
    """Validated inputs read from environment variables supplied by action.yml."""

    mode: str
    path: str
    fmt: str
    fail_on_leakage: bool
    fail_under: str
    leakage_only: bool
    episode_sidecar: str
    baseline: str
    fail_on_new: bool
    install_pyarrow: bool
    manifest: str
    attestation: str
    trust: str
    expect_release: str
    expect_dataset: str
    expect_version: str
    version: str
    source: str
    write_summary: bool
    comment_on_pr: bool
    report_path: Path
    json_path: Path


def _flag(env: Mapping[str, str], name: str, *, default: bool) -> bool:
    raw = env.get(name, "").strip().lower()
    if not raw:
        return default
    if raw in {"true", "1", "yes"}:
        return True
    if raw in {"false", "0", "no"}:
        return False
    message = f"Invalid boolean input for {name}: {raw!r}"
    raise ValueError(message)


def _text(env: Mapping[str, str], name: str, default: str = "") -> str:
    return env.get(name, "").strip() or default


def parse_config(env: Mapping[str, str]) -> ActionConfig:
    """Read and validate composite action inputs from environment variables."""
    mode = _text(env, "INPUT_MODE", "audit").lower()
    if mode not in _VALID_MODES:
        message = f"Unsupported mode {mode!r}; expected one of: audit, reconcile"
        raise ValueError(message)
    path = _text(env, "INPUT_PATH")
    if not path:
        message = "Input 'path' is required"
        raise ValueError(message)
    fmt = _text(env, "INPUT_FORMAT", "auto").lower()
    if fmt not in _VALID_FORMATS:
        message = f"Unsupported format {fmt!r}"
        raise ValueError(message)
    source = _text(env, "INPUT_SOURCE", "pypi").lower()
    if source not in _VALID_SOURCES:
        message = f"Unsupported source {source!r}; expected 'pypi' or 'local'"
        raise ValueError(message)
    version = _text(env, "INPUT_VERSION", "latest")
    if version != "latest" and not _VERSION_RE.fullmatch(version):
        message = f"Invalid PyPI version specifier: {version!r}"
        raise ValueError(message)
    return ActionConfig(
        mode=mode,
        path=path,
        fmt=fmt,
        fail_on_leakage=_flag(env, "INPUT_FAIL_ON_LEAKAGE", default=True),
        fail_under=_text(env, "INPUT_FAIL_UNDER"),
        leakage_only=_flag(env, "INPUT_LEAKAGE_ONLY", default=False),
        episode_sidecar=_text(env, "INPUT_EPISODE_SIDECAR"),
        baseline=_text(env, "INPUT_BASELINE"),
        fail_on_new=_flag(env, "INPUT_FAIL_ON_NEW", default=False),
        install_pyarrow=_flag(env, "INPUT_INSTALL_PYARROW", default=False),
        manifest=_text(env, "INPUT_MANIFEST", "MANIFEST.json"),
        attestation=_text(env, "INPUT_ATTESTATION"),
        trust=_text(env, "INPUT_TRUST"),
        expect_release=_text(env, "INPUT_EXPECT_RELEASE"),
        expect_dataset=_text(env, "INPUT_EXPECT_DATASET"),
        expect_version=_text(env, "INPUT_EXPECT_VERSION"),
        version=version,
        source=source,
        write_summary=_flag(env, "INPUT_WRITE_SUMMARY", default=True),
        comment_on_pr=_flag(env, "INPUT_COMMENT_ON_PR", default=False),
        report_path=Path(_text(env, "INPUT_REPORT_PATH", "datakeel-report.md")),
        json_path=Path(_text(env, "INPUT_JSON_PATH", "datakeel-report.json")),
    )


def _cli_prefix(config: ActionConfig) -> list[str]:
    if config.source == "local":
        sibling = Path(sys.executable).with_name("datakeel")
        if sibling.is_file():
            return [str(sibling)]
        binary = shutil.which("datakeel")
        if binary is not None:
            return [binary]
        return [sys.executable, "-c", "from datakeel.cli import main; main()"]
    uvx = shutil.which("uvx")
    if uvx is None:
        message = "uvx is required when source='pypi'; ensure astral-sh/setup-uv ran"
        raise RuntimeError(message)
    package = "datakeel" if config.version == "latest" else f"datakeel=={config.version}"
    prefix = [uvx, "--from", package]
    if config.install_pyarrow:
        prefix.extend(["--with", "pyarrow"])
    return [*prefix, "datakeel"]


def _audit_args(config: ActionConfig, report: Path) -> list[str]:
    argv = ["audit", config.path, "--format", config.fmt, "--json", "--report", str(report)]
    for flag, enabled in (
        ("--fail-on-leakage", config.fail_on_leakage),
        ("--leakage-only", config.leakage_only),
    ):
        if enabled:
            argv.append(flag)
    for flag, value in (
        ("--fail-under", config.fail_under),
        ("--episode-sidecar", config.episode_sidecar),
        ("--baseline", config.baseline),
    ):
        if value:
            argv.extend([flag, value])
    if config.fail_on_new:
        argv.append("--fail-on-new")
    return argv


def build_command(config: ActionConfig, report: Path | None = None) -> list[str]:
    """Construct the exact datakeel CLI argv without shell interpolation.

    ``report`` redirects the CLI's Markdown to a run-private location so that a report left
    at ``report-path`` by an earlier run can never be mistaken for this run's result.
    """
    argv = _cli_prefix(config)
    if config.mode == "audit":
        return [*argv, *_audit_args(config, report or config.report_path)]
    argv.extend(["reconcile", config.path, "--json"])
    if config.manifest and config.manifest != "MANIFEST.json":
        argv.extend(["--manifest", config.manifest])
    for flag, value in (
        ("--attestation", config.attestation),
        ("--trust", config.trust),
        ("--expect-release", config.expect_release),
        ("--expect-dataset", config.expect_dataset),
        ("--expect-version", config.expect_version),
    ):
        if value:
            argv.extend([flag, value])
    return argv


def render_reconcile_markdown(payload: dict[str, JsonItem], exit_code: int) -> str:
    """Format reconcile or attested-reconcile JSON receipts as readable GitHub Markdown."""
    status = "PASS" if exit_code == 0 else "FAIL"
    if "error" in payload and "categories" not in payload and "reconciliation" not in payload:
        reason = payload.get("reason") or payload.get("error")
        return f"# Datakeel delivery reconcile ({status})\n\n- Error: `{reason}`\n"
    raw_rec = payload.get("reconciliation")
    reconciliation = raw_rec if isinstance(raw_rec, dict) else payload
    raw_cats = reconciliation.get("categories")
    categories = raw_cats if isinstance(raw_cats, list) else []
    lines = [
        f"# Datakeel delivery reconcile ({status})",
        "",
        "| Category | Status | Differences |",
        "| --- | --- | ---: |",
    ]
    for category in categories:
        if not isinstance(category, dict):
            continue
        cat_status = "PASS" if category.get("passed") else "FAIL"
        raw_diffs = category.get("differences")
        diffs = len(raw_diffs) if isinstance(raw_diffs, list) else 0
        lines.append(f"| `{category.get('name', 'unknown')}` | {cat_status} | {diffs} |")
    review = reconciliation.get("delivery_review")
    # Defense in depth for older CLIs: a failed reconciliation never shows a review proof.
    if exit_code == 0 and isinstance(review, dict):
        lines.extend(
            [
                "",
                (
                    f"- Delivery review: `{review.get('rule', 'delivery-review')}` (leakage=0; "
                    f"{_REVIEW_SOURCE}, leakage not recomputed)"
                ),
            ]
        )
    attestation = payload.get("attestation")
    if isinstance(attestation, dict):
        lines.extend(
            [
                "",
                "## Cryptographic attestation",
                f"- Publisher: `{attestation.get('publisher', 'unknown')}`",
                f"- Policy version: `{attestation.get('policy_version', 'unknown')}`",
                f"- Release binding: {'PASS' if attestation.get('identity_verified') else 'FAIL'}",
                f"- Signed subjects: {'PASS' if attestation.get('subjects_verified') else 'FAIL'}",
            ]
        )
    if payload.get("error"):
        lines.extend(["", f"- Error: `{payload['error']}`"])
    return "\n".join(lines) + "\n"


def _error_block(detail: str) -> str:
    if "\n" not in detail:
        return f"- Error: `{detail}`\n"
    return "- Error:\n\n```text\n" + detail.replace("```", "'''") + "\n```\n"


def _fallback_error_markdown(
    mode: str,
    completed: subprocess.CompletedProcess[str],
    exit_code: int,
    parsed: dict[str, JsonItem] | None,
) -> str:
    raw_stdout, raw_stderr = completed.stdout, completed.stderr
    if exit_code == 0:
        return (
            f"# Datakeel {mode} (PASS)\n\n- No Markdown report was produced; see the JSON report.\n"
        )
    heading = f"# Datakeel {mode} failed (exit {exit_code})\n\n"
    if hint := unsupported_note(raw_stdout, raw_stderr):
        return heading + hint
    detail = raw_stdout.strip() or raw_stderr.strip() or f"Exited with status {exit_code}"
    if isinstance(parsed, dict):
        raw_err = parsed.get("error")
        if isinstance(raw_err, dict):
            detail = f"{raw_err.get('code', 'error')}: {raw_err.get('message', detail)}"
        elif raw_err is not None:
            detail = f"{raw_err}: {parsed.get('reason', '')}".strip(": ")
    return heading + _error_block(detail)


def _write_action_files(
    env: Mapping[str, str], config: ActionConfig, exit_code: int, md: str, recheck: str
) -> None:
    if out := _text(env, "GITHUB_OUTPUT"):
        passed = "true" if exit_code == 0 else "false"
        with Path(out).open("a", encoding="utf-8") as handle:
            handle.write(
                f"recheck={recheck}\npassed={passed}\nexit-code={exit_code}\n"
                f"report-path={config.report_path}\njson-path={config.json_path}\n"
            )
    if config.write_summary and (summary := _text(env, "GITHUB_STEP_SUMMARY")):
        with Path(summary).open("a", encoding="utf-8") as handle:
            handle.write(md if md.endswith("\n") else md + "\n")


def _resolve_markdown(
    config: ActionConfig,
    completed: subprocess.CompletedProcess[str],
    staged: Path,
    exit_code: int,
    parsed: dict[str, JsonItem] | None,
) -> str:
    """Return this run's report only: a staged CLI report if the audit finished, else an error."""
    if config.mode == "reconcile" and parsed is not None:
        markdown = render_reconcile_markdown(parsed, exit_code)
    elif exit_code in _COMPLETED_AUDIT and staged.is_file():
        markdown = staged.read_text(encoding="utf-8")
    else:
        markdown = _fallback_error_markdown(config.mode, completed, exit_code, parsed)
    return with_cli_note(markdown, config.source, config.version)


def _comment(env: Mapping[str, str], markdown: str) -> None:
    """Treat the sticky comment as a side channel that can never change the gate result."""
    try:
        post_pr_comment(env, markdown)
    except (OSError, ValueError, http.client.HTTPException) as error:
        sys.stderr.write(
            f"::warning::Datakeel pull request comment was not updated ({type(error).__name__}); "
            "the gate result is unchanged.\n"
        )


def run_action(env: Mapping[str, str]) -> int:
    """Execute the configured Datakeel gate, publish reports/outputs, and return its exit code."""
    config = parse_config(env)
    check_destinations(config)
    with tempfile.TemporaryDirectory(prefix="datakeel-action-") as temporary:
        # Resolve platform temp aliases (macOS /var) so confined report writers accept the path.
        staged = Path(temporary).resolve() / "report.md"
        completed = subprocess.run(  # noqa: S603  # Fixed validated CLI argv; no shell.
            build_command(config, staged), capture_output=True, text=True, check=False
        )
        parsed = parse_receipt(completed.stdout)
        exit_code = exit_status(completed.returncode, parsed)
        markdown = _resolve_markdown(config, completed, staged, exit_code, parsed)
    receipt = completed.stdout
    if parsed is None:
        detail = completed.stderr.strip() or receipt.strip() or f"exit_code_{completed.returncode}"
        fallback = {"error": {"code": "action_error", "message": detail}}
        receipt = json.dumps(fallback, indent=2) + "\n"
    publish_reports(config, markdown, receipt)
    recheck = recheck_state(parsed)
    _write_action_files(env, config, exit_code, markdown, recheck)
    if exit_code == 0 and recheck == "not-comparable":
        sys.stderr.write(NOT_COMPARABLE_WARNING)
    if config.comment_on_pr:
        _comment(env, markdown)
    sys.stdout.write(markdown)
    return exit_code


def main() -> None:
    """CLI entrypoint called by action.yml."""
    try:
        code = run_action(os.environ)
    except (OSError, RuntimeError, ValueError) as error:
        sys.stderr.write(f"Datakeel GitHub Action error: {error}\n")
        raise SystemExit(2) from error
    raise SystemExit(code)


if __name__ == "__main__":
    main()
