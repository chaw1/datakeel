# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Bind workflow JSON to explicit server-owned sources and frozen control fields."""

import re
from collections.abc import Iterator

from datakeel.core.errors import ValidationError
from datakeel.core.flow_policy_models import JsonValue, ValueOrigin
from datakeel.core.models import BoundaryModel

_PROJECTION_ARGUMENTS = 2
REFERENCE = re.compile(r"\$\{((?:inputs|steps)\.[a-zA-Z0-9_.-]+)\}")
_LITERAL_CONTROLS = frozenset(
    {"tool", "action", "actor", "authority", "approval_token", "operator"}
)
_RESOURCE_CONTROLS = frozenset(
    {
        "dataset_id",
        "asset_id",
        "asset_ids",
        "version_id",
        "version_ids",
        "revision_id",
        "revision",
        "file_ids",
        "sample_ids",
        "source_id",
        "model_id",
        "project_id",
        "release_id",
        "split_set_id",
        "annotator_id",
    }
)
_CALL_CONTROLS = (
    _RESOURCE_CONTROLS
    | _LITERAL_CONTROLS
    | {
        "destination",
        "endpoint",
        "url",
        "base_url",
        "connection_url",
        "credential_env",
        "credential_source",
        "target_url",
        "provider",
        "profile",
        "profile_id",
        "transcription_profile_id",
    }
)
# Registered control-bearing action arguments. Their nested object and array structure is frozen.
_CONFIG_CONTROLS = frozenset(
    {"pipeline", "vector_prepared", "prepared", "delivery_review", "request", "snapshot", "model"}
)
_NAMED_CONFIGS = frozenset({"request", "model"})


class ReferenceBinding(BoundaryModel):
    """Bind the root of a frozen input or completed step to its inherited readers."""

    source: str
    origin: ValueOrigin


class BindingContext(BoundaryModel):
    """Carry trusted sink scope and upstream origins separately from result JSON."""

    allowed_sinks: frozenset[str] = frozenset()
    bindings: tuple[ReferenceBinding, ...] = ()


class BoundValue(BoundaryModel):
    """Pair the resolved JSON with provenance derived from its source expression."""

    value: JsonValue
    origin: ValueOrigin


def references(value: JsonValue) -> Iterator[str]:
    """Enumerate declared dependencies without interpreting content obtained from a lookup."""
    if isinstance(value, str):
        yield from REFERENCE.findall(value)
    elif isinstance(value, list):
        for item in value:
            yield from references(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from references(item)


def value_origin(template: JsonValue, context: BindingContext) -> ValueOrigin:
    """Union all sources and meet all reader restrictions, including overwritten operands."""
    paths = frozenset(references(template))
    sources = set(paths)
    readers = context.allowed_sinks
    derived = any(path.startswith("steps.") for path in paths)
    for root in {".".join(path.split(".")[:2]) for path in paths}:
        inherited = [binding.origin for binding in context.bindings if binding.source == root]
        if not inherited:
            readers = frozenset[str]()
        for origin in inherited:
            sources.update(origin.sources)
            readers &= origin.allowed_sinks
            derived |= origin.trust == "derived"
    return ValueOrigin(
        trust="derived" if derived else ("input" if paths else "declaration"),
        sources=frozenset(sources),
        allowed_sinks=readers,
    )


def _bound_control(key: str, declaration: JsonValue, context: BindingContext) -> bool:
    if isinstance(declaration, list):
        return all(_bound_control(key, item, context) for item in declaration)
    if isinstance(declaration, dict):
        return False
    if not isinstance(declaration, str) or "${" not in declaration:
        return True
    return (
        key not in _LITERAL_CONTROLS
        and REFERENCE.fullmatch(declaration) is not None
        and value_origin(declaration, context).trust == "input"
    )


def _fixed_configuration(
    key: str,
    template: JsonValue,
    resolved: JsonValue,
    context: BindingContext,
    *,
    display_name: bool = False,
) -> bool:
    if isinstance(resolved, dict):
        return (
            isinstance(template, dict)
            and template.keys() == resolved.keys()
            and all(
                (display_name and k == "name" and isinstance(v, str))
                or _fixed_configuration(k, template[k], v, context)
                for k, v in resolved.items()
            )
        )
    if isinstance(resolved, list):
        if isinstance(template, str) and all(isinstance(v, str) for v in resolved):
            return _bound_control(key, template, context)
        return (
            isinstance(template, list)
            and len(template) == len(resolved)
            and all(
                _fixed_configuration(key, left, right, context)
                for left, right in zip(template, resolved, strict=True)
            )
        )
    return _bound_control(key, template, context)


def _file_filter(template: JsonValue, resolved: JsonValue) -> bool:
    if not isinstance(template, dict) or not isinstance(resolved, dict):
        return False
    projection = template.get("value")
    values = resolved.get("value")
    if not isinstance(projection, dict) or not isinstance(values, list):
        return False
    operands = projection.get("$pluck")
    return (
        template.keys() == {"field", "operator", "value"}
        and template["field"] == "id"
        and template["operator"] == "in"
        and isinstance(operands, list)
        and len(operands) == _PROJECTION_ARGUMENTS
        and isinstance(operands[0], str)
        and re.fullmatch(r"\$\{steps\.[a-zA-Z0-9_-]+\.data\.objects\}", operands[0]) is not None
        and operands[1] == "asset_ref.asset_id"
        and all(isinstance(item, str) for item in values)
    )


def _fixed_selection(template: JsonValue, result: JsonValue, context: BindingContext) -> bool:
    if (
        not isinstance(template, dict)
        or not isinstance(result, dict)
        or template.keys() != result.keys()
    ):
        return False
    for key, value in result.items():
        declared = template[key]
        if key in _RESOURCE_CONTROLS and _bound_control(key, declared, context):
            continue
        if _fixed_configuration(key, declared, value, context):
            continue
        if not (
            key == "filters"
            and result.get("dataset_id")
            and isinstance(declared, list)
            and isinstance(value, list)
            and len(declared) == len(value)
            and all(
                _fixed_configuration(key, expr, item, context) or _file_filter(expr, item)
                for expr, item in zip(declared, value, strict=True)
            )
        ):
            return False
    return True


def enforce_controls(template: JsonValue, resolved: JsonValue, context: BindingContext) -> None:
    """Require explicit declarations for effect controls in the resolved argument object."""
    # ToolStep, ApprovalStep and ParallelToolCall require an object template for arguments.
    # A bare reference or array at the root belongs to a wait, predicate, or output.
    if not isinstance(template, dict) or not isinstance(resolved, dict):
        return
    declaration = template
    _check_fields(declaration, resolved, _CALL_CONTROLS, context)
    for key in _CONFIG_CONTROLS.intersection(resolved):
        if key not in declaration or not _fixed_configuration(
            key, declaration[key], resolved[key], context, display_name=key in _NAMED_CONFIGS
        ):
            msg = "workflow_control_unbound"
            raise ValidationError(msg)
    if "selection" in resolved and not _fixed_selection(
        declaration.get("selection"), resolved["selection"], context
    ):
        msg = "workflow_control_unbound"
        raise ValidationError(msg)


def _check_fields(
    declaration: dict[str, JsonValue],
    resolved: dict[str, JsonValue],
    controls: frozenset[str],
    context: BindingContext,
) -> None:
    for key in controls.intersection(resolved):
        if key not in declaration or not _bound_control(key, declaration[key], context):
            msg = "workflow_control_unbound"
            raise ValidationError(msg)
