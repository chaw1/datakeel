# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Regression tests for the root composite GitHub Action and GHCR release workflow."""

from __future__ import annotations

import hashlib
import json
import shutil
import zipfile
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
import yaml

from datakeel.core.delivery_models import (
    DeliveryFile,
    DeliveryLineage,
    DeliveryManifest,
    DeliveryRecord,
    DeliveryRecords,
)
from datakeel.delivery.manifest import manifest_hash
from scripts import ci_action_github as gh_helper
from scripts import ci_action_runner as runner

ROOT = Path(__file__).resolve().parents[1]


def test_action_yml_schema_and_no_shell_injection() -> None:
    """action.yml passes every user input through env: and never interpolates inputs in run:."""
    spec = yaml.safe_load((ROOT / "action.yml").read_text(encoding="utf-8"))
    assert spec["runs"]["using"] == "composite"
    assert spec["branding"]["icon"] == "shield"
    assert spec["inputs"]["path"]["required"] is True
    for key in ("passed", "exit-code", "report-path", "json-path"):
        assert key in spec["outputs"]
    steps = spec["runs"]["steps"]
    assert any(
        "scripts.ci_action_runner" in str(step.get("run", ""))
        for step in steps
        if isinstance(step, dict)
    )
    for step in steps:
        run_block = str(step.get("run", ""))
        assert "${{ inputs." not in run_block


def test_action_audit_warehouse_sample_catches_leakage_and_passes_when_fixed(
    tmp_path: Path,
) -> None:
    """Running the action against the shipped 3-image sample fails on leakage, then passes."""
    sample_zip = ROOT / "docs/samples/warehouse-leakage-sample.zip"
    dataset = tmp_path / "sample"
    with zipfile.ZipFile(sample_zip) as archive:
        archive.extractall(dataset)

    output_file = tmp_path / "github_output.txt"
    summary_file = tmp_path / "github_summary.md"
    report_path = tmp_path / "out/report.md"
    json_path = tmp_path / "out/report.json"
    env = {
        "INPUT_MODE": "audit",
        "INPUT_PATH": str(dataset),
        "INPUT_FORMAT": "auto",
        "INPUT_FAIL_ON_LEAKAGE": "true",
        "INPUT_SOURCE": "local",
        "INPUT_WRITE_SUMMARY": "true",
        "INPUT_REPORT_PATH": str(report_path),
        "INPUT_JSON_PATH": str(json_path),
        "GITHUB_OUTPUT": str(output_file),
        "GITHUB_STEP_SUMMARY": str(summary_file),
    }

    exit_code = runner.run_action(env)
    assert exit_code == 1
    assert "passed=false" in output_file.read_text(encoding="utf-8")
    assert "exit-code=1" in output_file.read_text(encoding="utf-8")
    assert "cross_split_leakage" in summary_file.read_text(encoding="utf-8")
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["gate_failures"] == ["cross_split_leakage"]

    leaked_copy = next(dataset.rglob("loading-bay-copy"))
    shutil.rmtree(leaked_copy)
    output_file.write_text("", encoding="utf-8")
    summary_file.write_text("", encoding="utf-8")

    clean_code = runner.run_action(env)
    assert clean_code == 0
    assert "passed=true" in output_file.read_text(encoding="utf-8")
    assert "Gate: PASS" in summary_file.read_text(encoding="utf-8")


def _build_minimal_delivery(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    payload = b"verified-sample-bytes\n"
    data_file = directory / "files/item.txt"
    data_file.parent.mkdir(parents=True, exist_ok=True)
    data_file.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()

    records = DeliveryRecords(
        metadata={"release_note": "fixture"},
        files=(
            DeliveryRecord(
                path="files/item.txt",
                metadata={"source": "fixture"},
                annotation_count=0,
                label_count=0,
                source_version="ver-1",
                lineage_refs=("ver-1",),
            ),
        ),
    )
    (directory / "RECORDS.json").write_text(records.model_dump_json(indent=2), encoding="utf-8")

    base = DeliveryManifest(
        release_id="rel-1",
        tag="v1.0.0",
        dataset_id="ds-1",
        source_version="ver-1",
        metadata={"release_note": "fixture"},
        files=(
            DeliveryFile(
                path="files/item.txt",
                size=len(payload),
                sha256=digest,
                media_type="text/plain",
                source_version="ver-1",
                lineage_refs=("ver-1",),
                annotation_count=0,
                label_count=0,
                metadata={"source": "fixture"},
            ),
        ),
        lineage=(DeliveryLineage(version_id="ver-1", dataset_id="ds-1"),),
        file_count=1,
        total_bytes=len(payload),
        manifest_sha256="0" * 64,
    )
    manifest = base.model_copy(update={"manifest_sha256": manifest_hash(base)})
    (directory / "MANIFEST.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    return directory


def test_action_reconcile_mode_verifies_delivery_and_detects_tampering(tmp_path: Path) -> None:
    """Reconcile mode renders a six-category Markdown table and fails when a file is tampered."""
    pkg = _build_minimal_delivery(tmp_path / "pkg")
    output_file = tmp_path / "out.txt"
    summary_file = tmp_path / "summary.md"
    env = {
        "INPUT_MODE": "reconcile",
        "INPUT_PATH": str(pkg),
        "INPUT_SOURCE": "local",
        "INPUT_WRITE_SUMMARY": "true",
        "INPUT_REPORT_PATH": str(tmp_path / "reconcile.md"),
        "INPUT_JSON_PATH": str(tmp_path / "reconcile.json"),
        "GITHUB_OUTPUT": str(output_file),
        "GITHUB_STEP_SUMMARY": str(summary_file),
    }

    assert runner.run_action(env) == 0
    assert "passed=true" in output_file.read_text(encoding="utf-8")
    summary = summary_file.read_text(encoding="utf-8")
    assert "# Datakeel delivery reconcile (PASS)" in summary
    assert "| `hashes` | PASS | 0 |" in summary

    (pkg / "files/item.txt").write_bytes(b"tampered-sample-bytes\n")
    summary_file.write_text("", encoding="utf-8")
    assert runner.run_action(env) == 1
    assert "| `hashes` | FAIL | 1 |" in summary_file.read_text(encoding="utf-8")


def test_action_build_command_pypi_and_validation_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    """PyPI source builds exact uvx argv with optional pyarrow and rejects unsafe version input."""
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")
    cfg = runner.parse_config(
        {
            "INPUT_MODE": "audit",
            "INPUT_PATH": "./episodes",
            "INPUT_FORMAT": "lerobot",
            "INPUT_FAIL_ON_LEAKAGE": "true",
            "INPUT_EPISODE_SIDECAR": "sidecar.json",
            "INPUT_INSTALL_PYARROW": "true",
            "INPUT_VERSION": "0.28.0",
            "INPUT_SOURCE": "pypi",
        }
    )
    argv = runner.build_command(cfg)
    assert argv[:7] == [
        "/usr/bin/uvx",
        "--from",
        "datakeel==0.28.0",
        "--with",
        "pyarrow",
        "datakeel",
        "audit",
    ]
    assert "--episode-sidecar" in argv
    assert "sidecar.json" in argv

    for bad_env in (
        {"INPUT_PATH": "./data", "INPUT_MODE": "unknown"},
        {"INPUT_PATH": "", "INPUT_MODE": "audit"},
        {"INPUT_PATH": "./data", "INPUT_VERSION": "0.28.0;id"},
        {"INPUT_PATH": "./data", "INPUT_FORMAT": "bogus"},
    ):
        with pytest.raises(ValueError, match=r"Unsupported|required|Invalid"):
            runner.parse_config(bad_env)


def test_action_pr_comment_creates_and_updates_sticky_comment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sticky PR commenting posts once and patches the existing marker comment on reruns."""
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"number": 42}}), encoding="utf-8")
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def fake_request(
        _api_url: str,
        method: str,
        endpoint: str,
        _auth_header: str,
        body: dict[str, Any] | None = None,
    ) -> tuple[int, Any]:
        calls.append((method, endpoint, body))
        if method == "GET":
            return HTTPStatus.OK, (
                [{"id": 99, "body": "<!-- datakeel-ci-report -->\nold"}] if len(calls) > 2 else []
            )
        return (HTTPStatus.CREATED if method == "POST" else HTTPStatus.OK), {"id": 99}

    monkeypatch.setattr(gh_helper, "github_request", fake_request)
    env = {
        "GITHUB_EVENT_PATH": str(event),
        "GITHUB_REPOSITORY": "chaw1/datakeel",
        "GH_API_AUTH": "placeholder-ci-credential",
    }
    assert gh_helper.post_pr_comment(env, "# Report v1\n") is True
    assert calls[-1][0] == "POST"
    assert calls[-1][1] == "/repos/chaw1/datakeel/issues/42/comments"

    assert gh_helper.post_pr_comment(env, "# Report v2\n") is True
    assert calls[-1][0] == "PATCH"
    assert calls[-1][1] == "/repos/chaw1/datakeel/issues/comments/99"


def test_publish_ghcr_workflow_is_manual_multiarch_and_attested() -> None:
    """GHCR image publication stays manual, multi-arch, and provenance-attested."""
    workflow = yaml.safe_load(
        (ROOT / ".github/workflows/publish-ghcr.yml").read_text(encoding="utf-8")
    )
    triggers = workflow.get("on", workflow.get(True))
    assert list(triggers.keys()) == ["workflow_dispatch"]
    job = workflow["jobs"]["publish-ghcr"]
    assert job["permissions"]["packages"] == "write"
    assert job["permissions"]["attestations"] == "write"
    uses_list = [str(step.get("uses", "")) for step in job["steps"]]
    assert any(item.startswith("docker/build-push-action@") for item in uses_list)
    assert any(item.startswith("actions/attest-build-provenance@") for item in uses_list)
    build_step = next(
        step
        for step in job["steps"]
        if str(step.get("uses", "")).startswith("docker/build-push-action@")
    )
    assert build_step["with"]["platforms"] == "linux/amd64,linux/arm64"
    assert build_step["with"]["file"] == "Dockerfile"


def test_compose_demo_is_loopback_read_only_and_zero_key() -> None:
    """The live demo Compose template binds loopback only and enforces container hardening."""
    compose = yaml.safe_load((ROOT / "compose.demo.yaml").read_text(encoding="utf-8"))
    service = compose["services"]["demo"]
    assert service["ports"] == ["127.0.0.1:8765:8765"]
    assert service["read_only"] is True
    assert service["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in service["security_opt"]
    env_keys = set(service["environment"].keys())
    assert not any("API_KEY" in key or "SECRET" in key for key in env_keys)
