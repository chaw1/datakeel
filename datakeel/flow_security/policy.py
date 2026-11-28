# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Pure checking and intersection of closed finite task capabilities."""

from __future__ import annotations

from math import isfinite
from typing import TYPE_CHECKING

from datakeel.core.flow_policy_models import (
    ExactSet,
    FloatRange,
    IntRange,
    PolicyDecision,
    PolicySnapshot,
    TaskCapability,
    literal_key,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from datetime import datetime

    from datakeel.core.agent_models import ToolCall
    from datakeel.core.flow_policy_models import ArgumentRule, ExactValue, JsonValue, ValueOrigin


def _matches(rule: ArgumentRule, value: ExactValue) -> bool:
    if isinstance(rule, IntRange):
        return type(value) is int and rule.lower <= value <= rule.upper
    if isinstance(rule, FloatRange):
        return type(value) is float and rule.lower <= value <= rule.upper
    key = literal_key(value)
    return any(literal_key(candidate) == key for candidate in rule.values)


def _meet(left: ArgumentRule, right: ArgumentRule) -> ArgumentRule | None:
    if isinstance(left, ExactSet):
        values = tuple(value for value in left.values if _matches(right, value))
        return ExactSet(path=left.path, values=values) if values else None
    if isinstance(right, ExactSet):
        return _meet(right, left)
    if isinstance(left, IntRange) and isinstance(right, IntRange):
        low, high = max(left.lower, right.lower), min(left.upper, right.upper)
        return IntRange(path=left.path, lower=low, upper=high) if low <= high else None
    if isinstance(left, FloatRange) and isinstance(right, FloatRange):
        low, high = max(left.lower, right.lower), min(left.upper, right.upper)
        return FloatRange(path=left.path, lower=low, upper=high) if low <= high else None
    return None


def _intersect_cap(left: TaskCapability, right: TaskCapability) -> TaskCapability | None:
    origins = left.origins & right.origins
    if not origins or len(left.arguments) != len(right.arguments):
        return None
    rules: list[ArgumentRule] = []
    for first, second in zip(left.arguments, right.arguments, strict=True):
        if first.path != second.path or (rule := _meet(first, second)) is None:
            return None
        rules.append(rule)
    return TaskCapability(
        tool=left.tool,
        origins=origins,
        arguments=tuple(rules),
        targets=left.targets & right.targets,
    )


def intersect_policy(left: PolicySnapshot, right: PolicySnapshot) -> PolicySnapshot:
    """Intersect within one task identity, preserving the shorter lifetime and each restriction."""
    if (left.task_id, left.actor, left.dataset_id) != (
        right.task_id,
        right.actor,
        right.dataset_id,
    ):
        msg = "flow_scope_mismatch"
        raise ValueError(msg)
    caps = tuple(
        cap
        for current in left.capabilities
        if (proposal := right.capability(current.tool)) is not None
        and (cap := _intersect_cap(current, proposal)) is not None
    )
    expiry = min((v for v in (left.expires_at, right.expires_at) if v is not None), default=None)
    return PolicySnapshot(
        task_id=left.task_id,
        actor=left.actor,
        dataset_id=left.dataset_id,
        capabilities=caps,
        expires_at=expiry,
    )


def _leaves(values: dict[str, JsonValue]) -> Iterator[tuple[tuple[str, ...], JsonValue]]:
    pending: list[tuple[tuple[str, ...], JsonValue]] = [
        ((name,), value) for name, value in values.items()
    ]
    while pending:
        path, value = pending.pop()
        if isinstance(value, dict) and value:
            pending.extend(((*path, name), child) for name, child in value.items())
        else:
            yield path, value


def _allowed_value(rule: ArgumentRule, value: JsonValue) -> bool:
    if isinstance(value, list):
        if not all(isinstance(item, str) for item in value):
            return False
        return _matches(rule, tuple(item for item in value if isinstance(item, str)))
    if isinstance(value, dict) or (isinstance(value, float) and not isfinite(value)):
        return False
    return _matches(rule, value)


def _arguments_match(cap: TaskCapability, call: ToolCall, dataset_id: str) -> bool:
    rules = {rule.path: rule for rule in cap.arguments}
    for path, value in _leaves(call.arguments.root):
        rule = rules.pop(path, None)
        if rule is None or not _allowed_value(rule, value):
            return False
        if path[-1] == "dataset_id" and value != dataset_id:
            return False
    return not rules


def check_call(
    snapshot: PolicySnapshot,
    call: ToolCall,
    origin: ValueOrigin,
    *,
    actor: str,
    dataset_id: str | None,
    now: datetime,
) -> PolicyDecision:
    """Decide from server-bound identity, provenance and time before invoking a tool."""
    if actor != snapshot.actor:
        return PolicyDecision(reason="flow_actor")
    if dataset_id != snapshot.dataset_id:
        return PolicyDecision(reason="flow_dataset")
    if now.utcoffset() is None or (snapshot.expires_at is not None and now >= snapshot.expires_at):
        return PolicyDecision(reason="flow_expired")
    cap = snapshot.capability(call.name)
    if cap is None:
        return PolicyDecision(reason="flow_tool")
    if origin.trust not in cap.origins or call.name not in origin.allowed_sinks:
        return PolicyDecision(reason="flow_origin")
    return PolicyDecision(
        reason="allowed" if _arguments_match(cap, call, snapshot.dataset_id) else "flow_arguments"
    )
