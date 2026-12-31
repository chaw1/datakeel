# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Regression tests for the root composite GitHub Action and GHCR release workflow."""

from __future__ import annotations

import ast
import hashlib
import http.client
import json
import os
import shutil
import subprocess
import sys
import zipfile
from http import HTTPStatus
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml
from PIL import Image

from scripts import ci_action_github as gh_helper
from scripts import ci_action_runner as runner
from tests.delivery.conftest import package as delivery_fixture

pkg = delivery_fixture

ROOT = Path(__file__).resolve().parents[1]
RUN_LINE = 'python3 "${GITHUB_ACTION_PATH}/scripts/ci_action_runner.py"'
RUNNER_MODULES = (
    "ci_action_runner.py",
    "ci_action_github.py",
    "ci_action_summary.py",
    "ci_action_paths.py",
)


def _action_run_line() -> str:
    spec = yaml.safe_load((ROOT / "action.yml").read_text(encoding="utf-8"))
    return next(str(step["run"]) for step in spec["runs"]["steps"] if step.get("id") == "run")


def test_action_yml_schema_and_no_shell_injection() -> None:
    """action.yml passes every user input through env: and never interpolates inputs in run:."""
    spec = yaml.safe_load((ROOT / "action.yml").read_text(encoding="utf-8"))
    assert spec["runs"]["using"] == "composite"
    assert spec["branding"]["icon"] == "shield"
    assert spec["inputs"]["path"]["required"] is True
    for key in ("passed", "exit-code", "recheck", "report-path", "json-path"):
        assert key in spec["outputs"]
    # By file path: ``-m`` would import a caller's own scripts/ package from the workspace, and
    # PYTHONPATH would make a pinned PyPI release import this checkout's source instead.
    assert _action_run_line().strip() == RUN_LINE
    steps = spec["runs"]["steps"]
    for step in steps:
        run_block = str(step.get("run", ""))
        assert "${{ inputs." not in run_block
        assert "PYTHONPATH" not in run_block


def test_action_runner_modules_parse_as_python_3_9() -> None:
    """The job's own python3 runs the runner, so its modules avoid syntax newer than 3.9."""
    for name in RUNNER_MODULES:
        source = (ROOT / "scripts" / name).read_text(encoding="utf-8")
        ast.parse(source, filename=name, feature_version=(3, 9))


def _run_as_consumer(consumer: Path, inputs: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run the action.yml step from a fictional caller workspace, as GitHub runs it."""
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("bash is required to run the action.yml step")
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("INPUT_", "GITHUB_")) and key != "PYTHONPATH"
    }
    env["PATH"] = os.pathsep.join((str(Path(sys.executable).parent), env.get("PATH", "")))
    env.update(
        {
            "GITHUB_ACTION_PATH": str(ROOT),
            "GITHUB_OUTPUT": str(consumer / "outputs.txt"),
            "GITHUB_STEP_SUMMARY": str(consumer / "summary.md"),
            "INPUT_SOURCE": "local",
            **inputs,
        }
    )
    for name in ("outputs.txt", "summary.md"):
        (consumer / name).write_text("", encoding="utf-8")
    return subprocess.run(  # noqa: S603  # The fixed action.yml step in a temporary workspace.
        [bash, "-c", _action_run_line()],
        cwd=consumer,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_action_step_runs_in_a_consumer_repo_with_its_own_scripts_package(
    tmp_path: Path,
) -> None:
    """From a caller's workspace the step runs this runner and resolves paths in the workspace."""
    consumer = tmp_path / "consumer"
    (consumer / "data").mkdir(parents=True)
    (consumer / "scripts").mkdir()
    (consumer / "scripts/__init__.py").write_text("", encoding="utf-8")
    for name in RUNNER_MODULES:
        (consumer / "scripts" / name).write_text("raise SystemExit(97)\n", encoding="utf-8")
    for name in ("recheck-batch-1.jsonl", "recheck-batch-2-unassigned.jsonl"):
        shutil.copyfile(ROOT / "docs/samples" / name, consumer / "data" / name)

    first = _run_as_consumer(
        consumer,
        {
            "INPUT_PATH": "data/recheck-batch-1.jsonl",
            "INPUT_REPORT_PATH": "out/report-1.md",
            "INPUT_JSON_PATH": "out/receipt-1.json",
        },
    )
    assert first.returncode == 1, first.stderr
    assert (consumer / "outputs.txt").read_text(encoding="utf-8").splitlines() == [
        "recheck=",
        "passed=false",
        "exit-code=1",
        "report-path=out/report-1.md",
        "json-path=out/receipt-1.json",
    ]
    summary = (consumer / "summary.md").read_text(encoding="utf-8")
    assert summary == (consumer / "out/report-1.md").read_text(encoding="utf-8")
    assert "cross_split_leakage" in summary
    assert summary.splitlines()[-1].startswith(
        "Datakeel CLI: the copy already installed in this job (`source: local`)"
    )

    # Not comparable stays visible at exit 0: output, summary and a warning annotation.
    second = _run_as_consumer(
        consumer,
        {
            "INPUT_PATH": "data/recheck-batch-2-unassigned.jsonl",
            "INPUT_BASELINE": "out/receipt-1.json",
            "INPUT_FAIL_ON_LEAKAGE": "false",
            "INPUT_REPORT_PATH": "out/report-2.md",
            "INPUT_JSON_PATH": "out/receipt-2.json",
        },
    )
    assert second.returncode == 0, second.stderr
    assert (consumer / "outputs.txt").read_text(encoding="utf-8").splitlines()[:3] == [
        "recheck=not-comparable",
        "passed=true",
        "exit-code=0",
    ]
    assert "NOT COMPARABLE" in (consumer / "summary.md").read_text(encoding="utf-8")
    assert "::warning::Datakeel recheck NOT COMPARABLE" in second.stderr


def _stub_cli(monkeypatch: pytest.MonkeyPatch, script: str) -> None:
    def command(*_args: object) -> list[str]:
        return [sys.executable, "-c", script]

    monkeypatch.setattr(runner, "build_command", command)


@pytest.mark.parametrize(
    ("stderr", "returncode", "reason"),
    [
        (
            "usage: datakeel\ndatakeel: error: unrecognized arguments: --baseline receipt.json\n",
            2,
            "does not support these inputs",
        ),
        ("No receipt was produced", 0, "No receipt was produced"),
        ("error: No solution found when resolving tool dependencies\n", 1, "No solution found"),
    ],
)
def test_action_reports_a_cli_that_never_audited_as_exit_2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stderr: str,
    returncode: int,
    reason: str,
) -> None:
    """An older release rejecting an input, or an unresolvable one, is exit 2, never a verdict."""
    script = f"import sys; sys.stderr.write({stderr!r}); sys.exit({returncode})"
    _stub_cli(monkeypatch, script)
    outputs, summary = tmp_path / "outputs.txt", tmp_path / "summary.md"
    env = {
        "INPUT_PATH": "data/batch.jsonl",
        "INPUT_BASELINE": "receipt.json",
        "INPUT_VERSION": "0.29.0",
        "INPUT_REPORT_PATH": str(tmp_path / "report.md"),
        "INPUT_JSON_PATH": str(tmp_path / "report.json"),
        "GITHUB_OUTPUT": str(outputs),
        "GITHUB_STEP_SUMMARY": str(summary),
    }
    assert runner.run_action(env) == 2
    assert json.loads((tmp_path / "report.json").read_bytes())["error"]["code"] == "action_error"
    assert outputs.read_text(encoding="utf-8").splitlines()[:3] == [
        "recheck=",
        "passed=false",
        "exit-code=2",
    ]
    published = summary.read_text(encoding="utf-8")
    assert published.startswith("# Datakeel audit failed (exit 2)")
    assert reason in published
    assert published.splitlines()[-1] == (
        "Datakeel CLI: published PyPI release `datakeel==0.29.0` (pinned by `version`)."
    )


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
    baseline = tmp_path / "receipt-1.json"
    shutil.copyfile(json_path, baseline)

    clean_code = runner.run_action(
        {**env, "INPUT_BASELINE": str(baseline), "INPUT_FAIL_ON_NEW": "true"}
    )
    assert clean_code == 0
    assert "passed=true" in output_file.read_text(encoding="utf-8")
    assert "recheck=comparable" in output_file.read_text(encoding="utf-8")
    summary = summary_file.read_text(encoding="utf-8")
    assert "Gate: PASS" in summary
    assert "## Compared with baseline" in summary
    recheck = json.loads(json_path.read_text(encoding="utf-8"))["recheck"]
    assert recheck["comparable"] is True
    assert recheck["summary"]["still_present"] == recheck["summary"]["new"] == 0
    assert recheck["summary"]["no_longer_present"] >= 1
    assert "fixed" not in json.dumps(recheck).lower()


def test_action_reconcile_mode_verifies_delivery_and_detects_tampering(
    tmp_path: Path, pkg: Path
) -> None:
    """Reconcile mode renders a six-category Markdown table and fails when a file is tampered."""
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

    (pkg / "files/0.txt").write_bytes(b"tampered-sample-bytes\n")
    summary_file.write_text("", encoding="utf-8")
    assert runner.run_action(env) == 1
    assert "| `hashes` | FAIL | 1 |" in summary_file.read_text(encoding="utf-8")


def test_action_reports_only_this_run_after_input_error_on_reused_paths(tmp_path: Path) -> None:
    """A passing report left at report-path is replaced by this run's failure, never republished."""
    dataset = tmp_path / "dataset"
    for split, color in (("train", "red"), ("test", "blue")):
        (dataset / split).mkdir(parents=True)
        Image.new("RGB", (48, 48), color).save(dataset / split / "image.png")
    report, data = tmp_path / "out/report.md", tmp_path / "out/report.json"
    summary, outputs = tmp_path / "summary.md", tmp_path / "outputs.txt"
    env = {
        "INPUT_MODE": "audit",
        "INPUT_PATH": str(dataset),
        "INPUT_SOURCE": "local",
        "INPUT_REPORT_PATH": str(report),
        "INPUT_JSON_PATH": str(data),
        "GITHUB_OUTPUT": str(outputs),
        "GITHUB_STEP_SUMMARY": str(summary),
    }
    assert runner.run_action(env) == 0
    assert "Gate: PASS" in report.read_text(encoding="utf-8")
    summary.write_text("", encoding="utf-8")
    assert runner.run_action({**env, "INPUT_PATH": str(tmp_path / "missing")}) == 2
    published = summary.read_text(encoding="utf-8")
    assert published.startswith("# Datakeel audit failed (exit 2)")
    assert "PASS" not in published
    assert report.read_text(encoding="utf-8") == published
    assert json.loads(data.read_text(encoding="utf-8"))["error"]["code"] == "audit_input_error"
    assert outputs.read_text(encoding="utf-8").splitlines()[-4:-2] == [
        "passed=false",
        "exit-code=2",
    ]


def _sidecar(root: Path) -> None:
    identity = {"dataset_id": "test", "source_version": "v1"}
    camera = {
        "track_id": "cam",
        "source_id": "recording",
        "clock_domain": "device",
        "clock_kind": "capture",
        "start_tick": "0",
        "end_tick": "5",
        "ticks_per_second": "30",
    }
    episodes = [
        {"episode_id": split, "split": split, "tracks": [camera]} for split in ("train", "test")
    ]
    shard = {"schema_version": "episode-shard-v1", **identity, "episodes": episodes}
    raw = json.dumps(shard).encode()
    (root / "part.json").write_bytes(raw)
    ref = {"path": "part.json", "sha256": hashlib.sha256(raw).hexdigest()}
    index = {"schema_version": "episode-index-v1", **identity, "shards": [ref]}
    (root / "index.json").write_text(json.dumps(index), encoding="utf-8")


def test_action_lerobot_report_reaches_its_path_and_never_replaces_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The staged LeRobot report lands at report-path; outputs naming an input change nothing."""
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    _sidecar(dataset)
    report, receipt = tmp_path / "out/report.md", tmp_path / "out/report.json"
    summary = tmp_path / "summary.md"
    report.parent.mkdir()
    report.write_text("# Dataset audit\n\nGate: PASS\n", encoding="utf-8")
    env = {
        "INPUT_PATH": str(dataset),
        "INPUT_FORMAT": "lerobot",
        "INPUT_EPISODE_SIDECAR": "index.json",
        "INPUT_SOURCE": "local",
        "INPUT_REPORT_PATH": str(report),
        "INPUT_JSON_PATH": str(receipt),
        "GITHUB_STEP_SUMMARY": str(summary),
    }
    assert runner.run_action(env) == 1
    published = report.read_text(encoding="utf-8")
    assert published == summary.read_text(encoding="utf-8")
    assert published.startswith("# LeRobot episode audit\n")
    assert "Gate failures: cross_split_leakage" in published
    assert json.loads(receipt.read_text(encoding="utf-8"))["overlap_count"] == 1

    inputs = {path.name: path.read_bytes() for path in dataset.iterdir()}
    for misplaced in (
        {"INPUT_REPORT_PATH": str(dataset / "index.json")},
        {"INPUT_JSON_PATH": str(dataset / "part.json")},
        {"INPUT_JSON_PATH": str(report)},
        {"INPUT_BASELINE": str(receipt)},
    ):
        with pytest.raises(ValueError, match=r"overwrite|different files"):
            runner.run_action({**env, **misplaced})
    assert {path.name: path.read_bytes() for path in dataset.iterdir()} == inputs
    assert report.read_text(encoding="utf-8") == published

    # Outputs a previous run left inside the dataset folder may be replaced by the next run.
    inside = {
        **env,
        "INPUT_REPORT_PATH": str(dataset / "report.md"),
        "INPUT_JSON_PATH": str(dataset / "report.json"),
    }
    assert runner.run_action(inside) == 1
    assert runner.run_action(inside) == 1
    assert (dataset / "report.md").read_text(encoding="utf-8") == published

    # A dataset file that appears during the run is still protected at the final write-back.
    late = dataset / "late.json"
    script = f"import pathlib; pathlib.Path({late.as_posix()!r}).write_text('[]')"
    _stub_cli(monkeypatch, script)
    with pytest.raises(ValueError, match="overwrite"):
        runner.run_action({**env, "INPUT_JSON_PATH": str(late)})
    assert late.read_text(encoding="utf-8") == "[]"
    assert report.read_text(encoding="utf-8") == published


def test_action_refuses_output_aliases_and_inputs_before_running(tmp_path: Path, pkg: Path) -> None:
    """Reject ambiguous new names and protect external manifests and ordinary source JSON."""
    manifest = tmp_path / "reference.json"
    manifest.write_bytes((pkg / "MANIFEST.json").read_bytes())
    data = pkg / "annotations.json"
    data.write_bytes(b'{"error":"unknown label"}')
    linked = tmp_path / "link"
    linked.symlink_to(data)
    output = tmp_path / "new"
    env = {
        "INPUT_MODE": "reconcile",
        "INPUT_PATH": str(pkg),
        "INPUT_SOURCE": "local",
        "INPUT_MANIFEST": str(manifest),
        "INPUT_REPORT_PATH": str(output),
    }
    before = {path: path.read_bytes() for path in (manifest, data)}
    bad_name = tmp_path / "line\nbreak"
    for invalid in (tmp_path / "NEW", output / "file", manifest, data, linked, pkg, bad_name):
        with pytest.raises(ValueError, match=r"overwrite|different files|regular file|one line"):
            runner.run_action({**env, "INPUT_JSON_PATH": str(invalid)})
    audit = {**env, "INPUT_MODE": "audit", "INPUT_PATH": str(manifest)}
    with pytest.raises(ValueError, match="overwrite"):
        runner.run_action({**audit, "INPUT_JSON_PATH": str(data)})
    assert not output.exists()
    assert {path: path.read_bytes() for path in before} == before


def test_action_writeback_preserves_hardlinked_data(tmp_path: Path, pkg: Path) -> None:
    """Replacing an output linked to a dataset member preserves the source bytes."""
    source = pkg / "files/0.txt"
    original = source.read_bytes()
    report = tmp_path / "out.md"
    report.hardlink_to(source)
    env = {
        "INPUT_MODE": "reconcile",
        "INPUT_SOURCE": "local",
        "INPUT_PATH": str(pkg),
        "INPUT_REPORT_PATH": str(report),
        "INPUT_JSON_PATH": str(tmp_path / "out.json"),
    }
    assert runner.run_action(env) == 0
    assert source.read_bytes() == original
    assert report.read_text(encoding="utf-8").startswith("# Datakeel delivery reconcile (PASS)")


def test_action_comment_failure_does_not_change_gate_result(
    tmp_path: Path, pkg: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The sticky comment is a side channel: a network error leaves exit code and outputs intact."""

    def unreachable(_env: object, _markdown: str) -> bool:
        message = "network unreachable"
        raise OSError(message)

    monkeypatch.setattr(runner, "post_pr_comment", unreachable)
    outputs = tmp_path / "outputs.txt"
    env = {
        "INPUT_MODE": "reconcile",
        "INPUT_PATH": str(pkg),
        "INPUT_SOURCE": "local",
        "INPUT_COMMENT_ON_PR": "true",
        "INPUT_REPORT_PATH": str(tmp_path / "reconcile.md"),
        "INPUT_JSON_PATH": str(tmp_path / "reconcile.json"),
        "GITHUB_OUTPUT": str(outputs),
    }
    assert runner.run_action(env) == 0
    assert "passed=true" in outputs.read_text(encoding="utf-8")
    assert "::warning::Datakeel pull request comment was not updated (OSError)" in (
        capsys.readouterr().err
    )


def test_action_build_command_pypi_and_validation_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    """PyPI source builds exact uvx argv with optional pyarrow and rejects unsafe version input."""

    def find_binary(name: str) -> str:
        return f"/usr/bin/{name}"

    monkeypatch.setattr(shutil, "which", find_binary)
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
        {"INPUT_PATH": "./data", "INPUT_SOURCE": "bogus"},
        {"INPUT_PATH": "./data", "INPUT_FAIL_ON_NEW": "bogus"},
    ):
        with pytest.raises(ValueError, match=r"Unsupported|required|Invalid"):
            runner.parse_config(bad_env)


def test_action_pr_comment_creates_and_updates_sticky_comment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sticky PR commenting posts once and patches the existing marker comment on reruns."""
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"number": 42}}), encoding="utf-8")
    conn = Mock()
    monkeypatch.setattr(http.client, "HTTPSConnection", Mock(return_value=conn))
    old = b'[{"id": 99, "body": "<!-- datakeel-ci-report -->"}]'
    conn.getresponse.side_effect = [
        Mock(status=HTTPStatus.OK, read=Mock(return_value=b"[]")),
        Mock(status=HTTPStatus.CREATED, read=Mock(return_value=b"{}")),
        Mock(status=HTTPStatus.OK, read=Mock(return_value=old)),
        Mock(status=HTTPStatus.OK, read=Mock(return_value=b"{}")),
        Mock(status=HTTPStatus.FORBIDDEN, read=Mock(return_value=b"{}")),
        Mock(status=HTTPStatus.OK, read=Mock(return_value=old)),
        Mock(status=HTTPStatus.FORBIDDEN, read=Mock(return_value=b"{}")),
    ]
    env = {
        "GITHUB_EVENT_PATH": str(event),
        "GITHUB_REPOSITORY": "chaw1/datakeel",
        "GH_API_AUTH": "placeholder-ci-credential",
    }
    assert gh_helper.post_pr_comment(env, "# Report v1\n") is True
    assert conn.request.call_args.args == ("POST", "/repos/chaw1/datakeel/issues/42/comments")
    assert gh_helper.post_pr_comment(env, "# Report v2\n") is True
    assert conn.request.call_args.args == ("PATCH", "/repos/chaw1/datakeel/issues/comments/99")
    with pytest.raises(http.client.HTTPException, match="HTTP 403"):
        gh_helper.post_pr_comment(env, "# Report v3\n")
    assert conn.request.call_count == conn.close.call_count == 5
    with pytest.raises(http.client.HTTPException, match="HTTP 403"):
        gh_helper.post_pr_comment(env, "# Report v4\n")
    assert conn.request.call_count == conn.close.call_count == 7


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
