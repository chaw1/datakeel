# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Validate source and wheel specialist contracts before any model is called."""

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import ValidationError as ModelValidationError

from datakeel.actions.registry import action_definitions
from datakeel.core.errors import NotFoundError, ValidationError
from datakeel.core.settings import get_settings
from datakeel.delegation.models import AgentDefinition
from datakeel.ontology.functions import PARAMETER_MODELS, function_definitions


def is_read_only_agent(definition: AgentDefinition) -> bool:
    """Allow only declared reads, tool discovery and bounded nested delegation."""
    permitted = (frozenset(PARAMETER_MODELS) - {"ask_data"}) | {"tool_search", "delegate_agent"}
    return all(tool in permitted for tool in definition.tools)


def agents_path() -> Path:
    """Find identical bundled contracts from a checkout or installed wheel."""
    package = Path(__file__).resolve().parents[1]
    source = package.parent / "contracts" / "agents"
    return source if source.exists() else package / "_contracts" / "agents"


def _read(path: Path, reversible: dict[str, bool], known: set[str]) -> AgentDefinition:
    try:
        definition = AgentDefinition.model_validate(yaml.safe_load(path.read_text()))
    except ModelValidationError as error:
        located = [
            f"{path.name}:{'.'.join(map(str, item['loc']))}: {item['msg']}"
            for item in error.errors()
        ]
        raise ValidationError("; ".join(located)) from error
    except (OSError, yaml.YAMLError) as error:
        msg = f"{path.name}:document: {error}"
        raise ValidationError(msg) from error
    for index, tool in enumerate(definition.tools):
        reason = "unknown tool" if tool not in known else ""
        if tool in reversible and not reversible[tool]:
            reason = "irreversible actions are forbidden"
        if reason:
            msg = f"{path.name}:tools.{index}: {tool}: {reason}"
            raise ValidationError(msg)
    return definition


def _load_directory(directory: Path) -> tuple[AgentDefinition, ...]:
    _check_path(directory, directory)
    reversible = {item.id: item.reversible for item in action_definitions()}
    known = (
        {item.id for item in function_definitions()}
        | reversible.keys()
        | {"tool_search", "delegate_agent"}
    )
    definitions: list[AgentDefinition] = []
    names: set[str] = set()
    for path in sorted(directory.glob("*.yaml")):
        _check_path(path, directory)
        definition = _read(path, reversible, known)
        if definition.name in names:
            msg = f"{path.name}:name: duplicate agent {definition.name}"
            raise ValidationError(msg)
        names.add(definition.name)
        definitions.append(definition)
    if not definitions:
        msg = "agents:document: no agent definitions found"
        raise ValidationError(msg)
    return tuple(sorted(definitions, key=lambda item: item.name))


def _check_path(path: Path, directory: Path) -> None:
    if (
        path.is_symlink()
        or directory.is_symlink()
        or not path.resolve().is_relative_to(directory.resolve())
    ):
        msg = f"{path}:document: symlinks and paths outside the contract directory are forbidden"
        raise ValidationError(msg)


def load_agent(path: Path) -> AgentDefinition:
    """Validate one specialist using the same schemas and registry as directory loading."""
    _check_path(path, path.parent)
    reversible = {item.id: item.reversible for item in action_definitions()}
    return _read(
        path,
        reversible,
        set(PARAMETER_MODELS) | reversible.keys() | {"tool_search", "delegate_agent"},
    )


@lru_cache(maxsize=2)
def _bundled_agents(directory: Path) -> tuple[AgentDefinition, ...]:
    return _load_directory(directory)


def list_agents(directory: Path | None = None) -> list[AgentDefinition]:
    """Reject malformed or duplicate definitions with file and field locations."""
    if directory is not None:
        return list(_load_directory(directory))
    merged = {item.name: item for item in _bundled_agents(agents_path())}
    user = get_settings().home / "agents"
    _check_path(user, user)
    if user.exists() and any(user.glob("*.yaml")):
        merged.update((item.name, item) for item in _load_directory(user))
    return [merged[name].model_copy(deep=True) for name in sorted(merged)]


def delegate_tool_description() -> str:
    """Advertise registered specialist names compactly and in a stable order."""
    names = ", ".join(definition.name for definition in list_agents())
    return f"Delegate a bounded task to a named specialist: {names}."


def get_agent(name: str) -> AgentDefinition:
    """Resolve only registered names, never paths supplied by a model."""
    for definition in list_agents():
        if definition.name == name:
            return definition.model_copy(deep=True)
    msg = f"Unknown delegated agent: {name}"
    raise NotFoundError(msg)
