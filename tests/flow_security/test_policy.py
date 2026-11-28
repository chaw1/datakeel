# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Check the closed policy grammar and its semantics on a finite generated universe."""

from datetime import UTC, datetime, timedelta
from itertools import combinations, product

import pytest
from pydantic import JsonValue, ValidationError

from datakeel.core.agent_models import ToolCall
from datakeel.core.flow_policy_models import (
    ArgumentRule,
    ExactSet,
    ExactValue,
    FloatRange,
    IntRange,
    PolicySnapshot,
    ResourceRevision,
    TaskCapability,
    ValueOrigin,
)
from datakeel.core.models import JsonDocument
from datakeel.flow_security.policy import check_call, intersect_policy

NOW = datetime(2026, 1, 1, tzinfo=UTC)
ORIGIN = ValueOrigin(trust="input", allowed_sinks=frozenset({"read"}))
PATH = ("filter", "size")


def _snapshot(*rules: ArgumentRule) -> PolicySnapshot:
    cap = TaskCapability(tool="read", arguments=rules)
    return PolicySnapshot(
        task_id="task-demo", actor="reviewer", dataset_id="dataset-demo", capabilities=(cap,)
    )


def _call(values: dict[str, JsonValue]) -> ToolCall:
    return ToolCall(name="read", id="generated", arguments=JsonDocument(values))


def _accepts(snapshot: PolicySnapshot, values: dict[str, JsonValue]) -> bool:
    return check_call(
        snapshot, _call(values), ORIGIN, actor="reviewer", dataset_id="dataset-demo", now=NOW
    ).allowed


def _policies() -> list[PolicySnapshot]:
    universe: tuple[ExactValue, ...] = (True, 1, 2, 2.0)
    policies = [
        _snapshot(ExactSet(path=PATH, values=batch))
        for length in range(1, len(universe) + 1)
        for batch in combinations(universe, length)
    ]
    policies += [
        _snapshot(IntRange(path=PATH, lower=lo, upper=hi)) for lo in range(3) for hi in range(lo, 3)
    ]
    policies += [
        _snapshot(FloatRange(path=PATH, lower=lo, upper=hi))
        for lo in (1.0, 2.0)
        for hi in (2.0, 3.0)
    ]
    return [*policies, _snapshot(), _snapshot().model_copy(update={"capabilities": ()})]


def test_generated_intersection_is_the_semantic_meet() -> None:
    """Exhaustively compare all policy pairs over scalars and absent/extra input."""
    policies = _policies()
    universe: list[JsonValue] = [False, True, 0, 1, 2, 3, 1.0, 1.5, 2.0, 3.0, None, "2"]
    calls: list[dict[str, JsonValue]] = [
        {},
        {"filter": {}},
        {"filter": {"size": 2, "extra": 1}},
        *[{"filter": {"size": value}} for value in universe],
    ]
    for parent, proposal in product(policies, repeat=2):
        meet = intersect_policy(parent, proposal)
        assert meet.digest == intersect_policy(proposal, parent).digest
        assert intersect_policy(meet, meet).digest == meet.digest
        for args in calls:
            assert _accepts(meet, args) == (_accepts(parent, args) and _accepts(proposal, args))


def test_exact_control_literals_and_closed_shape() -> None:
    """Keep ordered file lists, JSON type and nested paths exact."""
    snap = _snapshot(
        ExactSet(path=("selection", "dataset_id"), values=("dataset-demo", "different")),
        ExactSet(path=("selection", "ids"), values=(("one", "two"),)),
        ExactSet(path=("write",), values=(True,)),
    )
    values: dict[str, JsonValue] = {
        "selection": {"dataset_id": "dataset-demo", "ids": ["one", "two"]},
        "write": True,
    }
    assert _accepts(snap, values)
    cases: tuple[dict[str, JsonValue], ...] = (
        {"write": 1},
        {"selection.dataset_id": "dataset-demo"},
        {"origin": "input"},
        {"selection": {"dataset_id": "different", "ids": ["one", "two"]}},
        {"selection": {"dataset_id": "dataset-demo", "ids": ["two", "one"]}},
        {"selection": {"dataset_id": "dataset-demo", "ids": ["one", 2]}},
        {"selection": {}},
        {"write": float("inf")},
    )
    for case in cases:
        assert not _accepts(snap, {**values, **case})


def test_digest_order_expiry_and_resource_intersection() -> None:
    """Fold task lifetime, file revisions, tools and trust into the intersection."""
    snap = _snapshot(ExactSet(path=PATH, values=(True, 1.0, 1, "1", "1")))
    a, b = ResourceRevision(id="file-a", revision="1"), ResourceRevision(id="file-a", revision="2")
    parent = snap.model_copy(
        update={
            "capabilities": (
                snap.capabilities[0].model_copy(update={"targets": frozenset({a, b})}),
            ),
            "expires_at": NOW + timedelta(minutes=1),
        }
    )
    proposal = snap.model_copy(
        update={
            "capabilities": (
                snap.capabilities[0].model_copy(
                    update={"targets": frozenset({b}), "origins": frozenset({"input", "derived"})}
                ),
            ),
            "expires_at": NOW,
        }
    )
    tightened = intersect_policy(parent, proposal)
    assert tightened.capabilities[0].targets == {b}
    assert tightened.capabilities[0].origins == {"input"}
    assert tightened.expires_at == NOW
    assert tightened.digest != parent.digest
    wire = parent.model_dump(mode="json")
    wire["capabilities"][0]["targets"].reverse()
    wire["capabilities"][0]["origins"].reverse()
    wire["capabilities"][0]["arguments"][0]["values"].reverse()
    wire["expires_at"] = "2026-01-01T08:01:00+08:00"
    assert PolicySnapshot.model_validate(wire).digest == parent.digest
    for field in ("actor", "task_id", "dataset_id"):
        with pytest.raises(ValueError, match="flow_scope_mismatch"):
            intersect_policy(parent, proposal.model_copy(update={field: "different"}))


def test_decisions_have_stable_content_free_reasons() -> None:
    """Fail closed on stale scopes, elapsed time, foreign actors, tools or origins."""
    snap = _snapshot().model_copy(update={"expires_at": NOW})
    call = _call({})
    before = NOW - timedelta(microseconds=1)
    cases = (
        ("flow_actor", call, ORIGIN, "stranger", "dataset-demo", before),
        ("flow_dataset", call, ORIGIN, "reviewer", None, before),
        ("flow_expired", call, ORIGIN, "reviewer", "dataset-demo", NOW),
        ("flow_expired", call, ORIGIN, "reviewer", "dataset-demo", before.replace(tzinfo=None)),
        (
            "flow_tool",
            call.model_copy(update={"name": "unknown"}),
            ORIGIN,
            "reviewer",
            "dataset-demo",
            before,
        ),
        (
            "flow_origin",
            call,
            ORIGIN.model_copy(update={"trust": "derived"}),
            "reviewer",
            "dataset-demo",
            before,
        ),
        ("flow_origin", call, ValueOrigin(trust="input"), "reviewer", "dataset-demo", before),
        ("flow_arguments", _call({"extra": "PRIVATE"}), ORIGIN, "reviewer", "dataset-demo", before),
    )
    for expected, candidate, origin, actor, dataset, now in cases:
        decision = check_call(snap, candidate, origin, actor=actor, dataset_id=dataset, now=now)
        assert not decision.allowed
        assert decision.reason == expected
        assert "PRIVATE" not in decision.model_dump_json()


def test_unsupported_declarations_never_build_a_policy() -> None:
    """Reject unprovable syntax before a snapshot can be installed."""
    cases: list[dict[str, JsonValue]] = [
        {"kind": "regex", "path": ["f"], "pattern": "x"},
        {"kind": "int", "path": ["size"], "lower": 4, "upper": 3},
        {"kind": "int", "path": ["size"], "lower": False, "upper": 4},
        {"kind": "float", "path": ["size"], "lower": 1.0, "upper": 0.0},
        {"kind": "float", "path": ["size"], "lower": 1, "upper": 5.0},
        {"kind": "float", "path": ["size"], "lower": float("-inf"), "upper": 5},
        {"kind": "exact", "path": ["f"], "values": []},
        {"kind": "exact", "path": ["f"], "values": [{"allow": True}]},
        {"kind": "exact", "path": ["f"], "values": [1], "pattern": "allow"},
    ]
    for rule in cases:
        with pytest.raises(ValidationError):
            TaskCapability.model_validate({"tool": "read", "arguments": [rule]})
    exact = ExactSet(path=("selection",), values=("alpha",))
    for other in (exact, ExactSet(path=("selection", "dataset_id"), values=("a",))):
        with pytest.raises(ValidationError, match="overlapping"):
            TaskCapability(tool="read", arguments=(exact, other))
    snap = _snapshot()
    with pytest.raises(ValidationError, match="duplicate tool"):
        PolicySnapshot.model_validate({**snap.model_dump(), "capabilities": snap.capabilities * 2})
    for extra in (
        {"schema_version": "2"},
        {"approval_token": "unused"},
        {"expires_at": "2026-01-01"},
    ):
        with pytest.raises(ValidationError):
            PolicySnapshot.model_validate({**snap.model_dump(), **extra})
    with pytest.raises(ValidationError, match="frozen"):
        snap.actor = "new"  # type: ignore[misc]  # Runtime contract deliberately reassigned.


def test_signed_zero_interval_endpoints_share_one_digest() -> None:
    """Equal ordered endpoints must have an order-independent meet identity."""
    negative = _snapshot(FloatRange(path=PATH, lower=-0.0, upper=-0.0))
    positive = _snapshot(FloatRange(path=PATH, lower=0.0, upper=0.0))
    assert negative.digest == positive.digest
    assert (
        intersect_policy(negative, positive).digest == intersect_policy(positive, negative).digest
    )
    for zero in (-0.0, 0.0):
        assert _accepts(negative, {"filter": {"size": zero}})
