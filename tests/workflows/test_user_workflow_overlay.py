# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Overlay discovery and offline reports preserve file locations and graph validation."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import yaml

from datakeel.core.errors import ValidationError
from datakeel.workflows.contracts import validate_all_contracts
from datakeel.workflows.loader import check_contract_path, get_workflow, list_workflows
from tests.workflows.test_definitions import definition, output, tool

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def workflows_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Select an isolated user directory without touching bundled workflow YAML."""
    monkeypatch.setenv("DATAKEEL_HOME", str(tmp_path / "user-home"))
    directory = tmp_path / "user-home" / "workflows"
    directory.mkdir(parents=True)
    return directory


def write_workflow(directory: Path, identity: str) -> Path:
    """Publish a minimal acyclic read workflow in an isolated directory."""
    value = definition([tool(), output()]).model_copy(update={"id": identity})
    path = directory / f"{identity}.yaml"
    path.write_text(yaml.safe_dump(value.model_dump(mode="json")))
    return path


def test_user_workflow_add_override_and_edit_take_effect(workflows_dir: Path) -> None:
    """User identity wins over bundled identity, with deterministic ordering and fresh reads."""
    path = write_workflow(workflows_dir, "dataset-health")
    write_workflow(workflows_dir, "aaa-user")
    workflows = list_workflows()
    assert [item.id for item in workflows] == sorted(item.id for item in workflows)
    assert len(workflows) == 5
    assert get_workflow("dataset-health").name == "Example"
    path.write_text(path.read_text().replace("name: Example", "name: Updated"))
    assert get_workflow("dataset-health").name == "Updated"
    path.unlink()
    assert get_workflow("dataset-health").entry == "pipeline"


@pytest.mark.parametrize("outside", [False, True])
def test_user_workflow_symlink_rejected(
    workflows_dir: Path, tmp_path: Path, *, outside: bool
) -> None:
    """Neither internal nor escaping file symlinks may become workflow definitions."""
    target = write_workflow(tmp_path if outside else workflows_dir, "target")
    (workflows_dir / "linked.yaml").symlink_to(target)
    with pytest.raises(ValidationError, match="symlink"):
        list_workflows()
    report = validate_all_contracts()
    assert any(not item.valid and "linked.yaml" in item.path for item in report.items)


def test_user_workflow_directory_symlink_and_resolved_escape_are_rejected(
    workflows_dir: Path, tmp_path: Path
) -> None:
    """Check the user root itself and resolved containment before reading bytes."""
    with pytest.raises(ValidationError, match="outside"):
        check_contract_path(tmp_path / "outside.yaml", workflows_dir)
    workflows_dir.rmdir()
    workflows_dir.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValidationError, match="symlink"):
        list_workflows()
    assert not validate_all_contracts().valid


@pytest.mark.parametrize("broken", ["yaml", "cycle", "tool", "reference"])
def test_invalid_overlay_errors_include_file_and_field(workflows_dir: Path, broken: str) -> None:
    """Invalid YAML, cycles, unknown tools and unavailable references fail before a run starts."""
    path = write_workflow(workflows_dir, "broken")
    if broken == "yaml":
        path.write_text("steps: [")
    else:
        text = path.read_text()
        text = text.replace("next: last", "next: first") if broken == "cycle" else text
        text = text.replace("list_datasets", "invented") if broken == "tool" else text
        text = (
            text.replace("value: done", "value: ${steps.missing.data}")
            if broken == "reference"
            else text
        )
        path.write_text(text)
    with pytest.raises(ValidationError, match=r"broken\.yaml:"):
        list_workflows()
    report = validate_all_contracts()
    item = next(item for item in report.items if item.path == str(path))
    assert not item.valid
    assert all(error.startswith(f"{path}:") for error in item.errors)
    assert any(item.valid for item in report.items)


def test_duplicate_workflows_report_error_but_overrides_are_valid(workflows_dir: Path) -> None:
    """Report duplicates within a directory while accepting identities shared with bundled files."""
    path = write_workflow(workflows_dir, "dataset-health")
    assert validate_all_contracts().valid
    (workflows_dir / "second.yaml").write_text(path.read_text())
    with pytest.raises(ValidationError, match="duplicate workflow"):
        list_workflows()
    assert any(
        "duplicate workflow" in error
        for item in validate_all_contracts().items
        for error in item.errors
    )


def test_contract_report_checks_paths_kinds_and_empty_directories(
    workflows_dir: Path, tmp_path: Path
) -> None:
    """Explicit targets validate only their files, and empty or missing targets cannot pass."""
    path = write_workflow(workflows_dir, "single")
    report = validate_all_contracts(target_path=path)
    assert report.valid
    assert [(item.source, item.kind, item.identity) for item in report.items] == [
        ("path", "workflow", "single")
    ]
    assert not validate_all_contracts(target_path=path, kind="agent").valid
    assert validate_all_contracts(target_path=workflows_dir).valid
    assert not validate_all_contracts(target_path=tmp_path / "missing.yaml").valid
    path.unlink()
    assert not validate_all_contracts(target_path=workflows_dir).valid
    assert validate_all_contracts().valid
