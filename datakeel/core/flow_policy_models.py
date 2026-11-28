# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Immutable wire grammar for version-one finite task policies."""

import hashlib
import json
from datetime import UTC
from itertools import pairwise
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    Field,
    JsonValue,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from datakeel.core.models import BoundaryModel

__all__ = [
    "ArgumentRule",
    "ExactSet",
    "ExactValue",
    "FiniteFloat",
    "FloatRange",
    "Identity",
    "IntRange",
    "JsonValue",
    "KeyPath",
    "PolicyDecision",
    "PolicySnapshot",
    "Reason",
    "ResourceRevision",
    "TaskCapability",
    "Trust",
    "ValueOrigin",
    "literal_key",
]

type Identity = Annotated[StrictStr, Field(min_length=1)]
type KeyPath = Annotated[tuple[Identity, ...], Field(min_length=1)]
type FiniteFloat = Annotated[StrictFloat, Field(allow_inf_nan=False)]
type ExactValue = StrictStr | StrictBool | StrictInt | FiniteFloat | tuple[StrictStr, ...] | None
type Trust = Literal["declaration", "input", "derived"]


def literal_key(value: ExactValue) -> str:
    """Use JSON type identity, keeping true, 1 and 1.0 distinct."""
    return json.dumps(value, separators=(",", ":"), allow_nan=False)


class ExactSet(BoundaryModel):
    """Require one exact scalar or one exact, ordered array of strings."""

    kind: Literal["exact"] = "exact"
    path: KeyPath
    values: Annotated[tuple[ExactValue, ...], Field(min_length=1)]

    @field_validator("values")
    @classmethod
    def order_values(cls, values: tuple[ExactValue, ...]) -> tuple[ExactValue, ...]:
        """Canonicalize typed membership independently of enumeration order."""
        unique = {literal_key(value): value for value in values}
        return tuple(unique[key] for key in sorted(unique))


class IntRange(BoundaryModel):
    """Require a JSON integer in a closed finite interval."""

    kind: Literal["int"] = "int"
    path: KeyPath
    lower: StrictInt
    upper: StrictInt

    @model_validator(mode="after")
    def valid_bounds(self) -> Self:
        """Reject inverted interval declarations."""
        if self.lower > self.upper:
            msg = "inverted integer interval"
            raise ValueError(msg)
        return self


class FloatRange(BoundaryModel):
    """Require a finite JSON floating-point value in a closed interval."""

    kind: Literal["float"] = "float"
    path: KeyPath
    lower: FiniteFloat
    upper: FiniteFloat

    @field_validator("lower", "upper", mode="before")
    @classmethod
    def require_float(cls, value: object) -> float:
        """Refuse integer bounds whose conversion could silently round outwards."""
        if type(value) is not float:
            msg = "floating-point bounds require JSON floats"
            raise ValueError(msg)
        return 0.0 if value == 0.0 else value

    @model_validator(mode="after")
    def valid_bounds(self) -> Self:
        """Reject inverted interval declarations."""
        if self.lower > self.upper:
            msg = "inverted floating-point interval"
            raise ValueError(msg)
        return self


type ArgumentRule = Annotated[ExactSet | IntRange | FloatRange, Field(discriminator="kind")]


class ResourceRevision(BoundaryModel):
    """Name one exact default-namespace file revision within the selected dataset."""

    id: Identity
    revision: Identity

    def __hash__(self) -> int:
        """Key file membership by its exact immutable identity pair."""
        return hash((self.id, self.revision))


class TaskCapability(BoundaryModel):
    """Conjoin an exact tool, a closed argument shape, origins and file targets."""

    tool: Identity
    arguments: tuple[ArgumentRule, ...] = ()
    origins: Annotated[frozenset[Trust], Field(min_length=1)] = frozenset({"declaration", "input"})
    targets: frozenset[ResourceRevision] = frozenset()

    @field_validator("arguments")
    @classmethod
    def order_arguments(cls, rules: tuple[ArgumentRule, ...]) -> tuple[ArgumentRule, ...]:
        """Enforce one complete, unambiguous shape per tool."""
        ordered = tuple(sorted(rules, key=lambda rule: rule.path))
        for left, right in pairwise(ordered):
            if right.path[: len(left.path)] == left.path:
                msg = "duplicate or overlapping argument paths"
                raise ValueError(msg)
        return ordered


class ValueOrigin(BoundaryModel):
    """Server binding of data sources, trust and their common permitted tools."""

    trust: Trust
    sources: frozenset[Identity] = frozenset()
    allowed_sinks: frozenset[Identity] = frozenset()


class PolicySnapshot(BoundaryModel):
    """Bind the finite capabilities to one selected task, principal and dataset."""

    schema_version: Literal["1"] = "1"
    task_id: Identity
    actor: Identity
    dataset_id: Identity
    capabilities: tuple[TaskCapability, ...] = ()
    expires_at: AwareDatetime | None = None

    @field_validator("capabilities")
    @classmethod
    def order_tools(cls, capabilities: tuple[TaskCapability, ...]) -> tuple[TaskCapability, ...]:
        """Allow at most one conjunction per exact tool name."""
        if len({cap.tool for cap in capabilities}) != len(capabilities):
            msg = "duplicate tool in task capabilities"
            raise ValueError(msg)
        return tuple(sorted(capabilities, key=lambda cap: cap.tool))

    def capability(self, tool: str) -> TaskCapability | None:
        """Find the one capability that can constrain this invocation."""
        return next((cap for cap in self.capabilities if cap.tool == tool), None)

    @property
    def digest(self) -> str:
        """Hash canonical rules, UTC expiry and the complete trusted task identity."""
        content = self.model_dump(mode="json")
        if self.expires_at is not None:
            content["expires_at"] = self.expires_at.astimezone(UTC).isoformat()
        for wire, cap in zip(content["capabilities"], self.capabilities, strict=True):
            wire["origins"] = sorted(cap.origins)
            wire["targets"] = [
                target.model_dump()
                for target in sorted(cap.targets, key=lambda t: (t.id, t.revision))
            ]
        encoded = json.dumps(content, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return hashlib.sha256(encoded.encode()).hexdigest()


type Reason = Literal[
    "allowed",
    "flow_actor",
    "flow_dataset",
    "flow_expired",
    "flow_tool",
    "flow_origin",
    "flow_arguments",
]


class PolicyDecision(BoundaryModel):
    """Expose a stable decision code without leaking any call values."""

    reason: Reason

    @property
    def allowed(self) -> bool:
        """Derive the bit from its unique success code."""
        return self.reason == "allowed"
