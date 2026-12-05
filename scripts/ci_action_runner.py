# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Stdlib runner invoked by the root composite GitHub Action (action.yml)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

from scripts.ci_action_github import JsonItem, post_pr_comment

_VERSION_RE = re.compile(r"^[A-Za-z0-9._+-]+$")
_VALID_MODES = frozenset({"audit", "reconcile"})
_VALID_SOURCES = frozenset({"pypi", "local"})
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
    episode_sidecar: str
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
        episode_sidecar=_text(env, "INPUT_EPISODE_SIDECAR"),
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


def build_command(config: ActionConfig) -> list[str]:
    """Construct the exact datakeel CLI argv without shell interpolation."""
    argv = _cli_prefix(config)
    if config.mode == "audit":
        argv.extend(
            [
                "audit",
                config.path,
                "--format",
                config.fmt,
                "--json",
                "--report",
                str(config.report_path),
            ]
        )
        if config.fail_on_leakage:
            argv.append("--fail-on-leakage")
        if config.fail_under:
            argv.extend(["--fail-under", config.fail_under])
        if config.episode_sidecar:
            argv.extend(["--episode-sidecar", config.episode_sidecar])
        return argv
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


def _parse_json(text: str) -> JsonItem:
    loaded: JsonItem = json.loads(text)
    return loaded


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
    if isinstance(review, dict):
        lines.extend(
            ["", f"- Delivery review: `{review.get('rule', 'delivery-review')}` (leakage=0)"]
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


def _fallback_error_markdown(mode: str, raw_stdout: str, raw_stderr: str, exit_code: int) -> str:
    detail = raw_stdout.strip() or raw_stderr.strip() or f"Exited with status {exit_code}"
    try:
        parsed: JsonItem = _parse_json(raw_stdout)
    except json.JSONDecodeError:
        parsed = None
    if isinstance(parsed, dict):
        raw_err = parsed.get("error")
        if isinstance(raw_err, dict):
            detail = f"{raw_err.get('code', 'error')}: {raw_err.get('message', detail)}"
        elif raw_err is not None:
            detail = f"{raw_err}: {parsed.get('reason', '')}".strip(": ")
    return f"# Datakeel {mode} failed (exit {exit_code})\n\n- Error: `{detail}`\n"


def _write_action_files(
    env: Mapping[str, str], config: ActionConfig, exit_code: int, md: str
) -> None:
    if out := _text(env, "GITHUB_OUTPUT"):
        passed = "true" if exit_code == 0 else "false"
        with Path(out).open("a", encoding="utf-8") as handle:
            handle.write(
                f"passed={passed}\nexit-code={exit_code}\n"
                f"report-path={config.report_path}\njson-path={config.json_path}\n"
            )
    if config.write_summary and (summary := _text(env, "GITHUB_STEP_SUMMARY")):
        with Path(summary).open("a", encoding="utf-8") as handle:
            handle.write(md if md.endswith("\n") else md + "\n")


def _resolve_markdown(
    config: ActionConfig, raw_stdout: str, raw_stderr: str, exit_code: int
) -> str:
    if config.mode == "reconcile":
        try:
            parsed: JsonItem = _parse_json(raw_stdout) if raw_stdout.strip() else {}
        except json.JSONDecodeError:
            markdown = _fallback_error_markdown(config.mode, raw_stdout, raw_stderr, exit_code)
        else:
            markdown = (
                render_reconcile_markdown(parsed, exit_code)
                if isinstance(parsed, dict)
                else _fallback_error_markdown(config.mode, raw_stdout, raw_stderr, exit_code)
            )
        config.report_path.write_text(markdown, encoding="utf-8")
        return markdown
    if config.report_path.is_file():
        return config.report_path.read_text(encoding="utf-8")
    markdown = _fallback_error_markdown(config.mode, raw_stdout, raw_stderr, exit_code)
    config.report_path.write_text(markdown, encoding="utf-8")
    return markdown


def run_action(env: Mapping[str, str]) -> int:
    """Execute the configured Datakeel gate, publish reports/outputs, and return its exit code."""
    config = parse_config(env)
    config.report_path.parent.mkdir(parents=True, exist_ok=True)
    config.json_path.parent.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(  # noqa: S603  # Fixed validated CLI argv; no shell.
        build_command(config), capture_output=True, text=True, check=False
    )
    if completed.stdout.strip():
        config.json_path.write_text(completed.stdout, encoding="utf-8")
    else:
        fallback = {"error": completed.stderr.strip() or f"exit_code_{completed.returncode}"}
        config.json_path.write_text(json.dumps(fallback, indent=2) + "\n", encoding="utf-8")
    markdown = _resolve_markdown(config, completed.stdout, completed.stderr, completed.returncode)
    _write_action_files(env, config, completed.returncode, markdown)
    if config.comment_on_pr:
        post_pr_comment(env, markdown)
    sys.stdout.write(markdown)
    return completed.returncode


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
