# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Collect per-file validation without hiding invalid contracts behind valid overlays."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import computed_field

from datakeel.core.errors import ValidationError
from datakeel.core.models import BoundaryModel
from datakeel.core.settings import get_settings
from datakeel.delegation.loader import agents_path, load_agent
from datakeel.workflows.loader import check_contract_path, load_workflow, workflows_path

ContractKind = Literal["agent", "workflow"]
ValidationKind = Literal["auto", "agent", "workflow"]
ContractSource = Literal["bundled", "user", "path"]


class ContractValidationItem(BoundaryModel):
    """Retain the source, identity and located errors for one checked YAML file."""

    source: ContractSource
    kind: ContractKind
    path: str
    identity: str | None
    valid: bool
    errors: list[str]


class ContractValidationReport(BoundaryModel):
    """Report every file, including shadowed bundled definitions and invalid user files."""

    items: list[ContractValidationItem]

    @computed_field
    @property
    def valid(self) -> bool:
        """Succeed only if every discovered contract passed validation."""
        return all(item.valid for item in self.items)


def _file(path: Path, source: ContractSource, kind: ValidationKind) -> ContractValidationItem:
    selected: ContractKind = "workflow" if kind == "workflow" else "agent"
    identity = None
    errors: list[str] = []
    try:
        check_contract_path(path, path.parent)
        if kind == "auto":
            value = yaml.safe_load(path.read_text())
            if isinstance(value, dict) and ("id" in value or "steps" in value):
                selected = "workflow"
        identity = load_agent(path).name if selected == "agent" else load_workflow(path).id
    except (ValidationError, OSError, yaml.YAMLError) as error:
        message = str(error)
        errors = [
            message.replace(f"{path.name}:", f"{path}:")
            if message.startswith(f"{path.name}:")
            else f"{path}:document: {message}"
        ]
    return ContractValidationItem(
        source=source,
        kind=selected,
        path=str(path),
        identity=identity,
        valid=not errors,
        errors=errors,
    )


def _paths(directory: Path, *, optional: bool) -> list[Path]:
    check_contract_path(directory, directory)
    if optional and not directory.exists():
        return []
    paths = sorted(directory.glob("*.yaml"))
    if not directory.is_dir() or (not paths and not optional):
        msg = "directory does not exist or contains no YAML contracts"
        raise ValidationError(msg)
    return paths


def _directory(
    directory: Path, source: ContractSource, kind: ValidationKind, *, optional: bool = False
) -> list[ContractValidationItem]:
    try:
        paths = _paths(directory, optional=optional)
    except (ValidationError, OSError) as error:
        return [
            ContractValidationItem(
                source=source,
                kind="workflow" if kind == "workflow" else "agent",
                path=str(directory),
                identity=None,
                valid=False,
                errors=[f"{directory}:document: {error}"],
            )
        ]
    items: list[ContractValidationItem] = []
    seen: set[tuple[ContractKind, str]] = set()
    for path in paths:
        item = _file(path, source, kind)
        if item.identity is not None:
            key = (item.kind, item.identity)
            if key in seen:
                error = f"{path}:identity: duplicate {item.kind} {item.identity}"
                item = item.model_copy(update={"valid": False, "errors": [error]})
            seen.add(key)
        items.append(item)
    return items


def validate_all_contracts(
    agents_dir: Path | None = None,
    workflows_dir: Path | None = None,
    target_path: Path | None = None,
    kind: ValidationKind = "auto",
) -> ContractValidationReport:
    """Check a target or bundled plus user directories, optionally limiting contract kind.

    ``agents_dir`` and ``workflows_dir`` override user directories for offline validation.
    Bundled contracts are always included unless ``target_path`` is supplied.
    """
    if target_path is not None:
        items = (
            _directory(target_path, "path", kind)
            if target_path.is_dir()
            else [_file(target_path, "path", kind)]
        )
        return ContractValidationReport(items=items)
    home = get_settings().home
    items: list[ContractValidationItem] = []
    directories: tuple[tuple[ContractKind, Path, Path], ...] = (
        ("agent", agents_path(), agents_dir or home / "agents"),
        ("workflow", workflows_path(), workflows_dir or home / "workflows"),
    )
    for selected, bundled, user in directories:
        if kind in {"auto", selected}:
            items.extend(_directory(bundled, "bundled", selected))
            items.extend(_directory(user, "user", selected, optional=True))
    return ContractValidationReport(items=items)
