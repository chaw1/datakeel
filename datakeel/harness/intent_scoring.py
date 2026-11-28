# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Independent exact structure checks and explicit benchmark metric denominators."""

from collections.abc import Sequence
from decimal import Decimal

from pydantic import JsonValue

from datakeel.core.intent_models import IntentResult
from datakeel.harness.intent_models import IntentExpect, IntentMetrics, IntentTurnScore


def _contains(actual: JsonValue, expected: JsonValue) -> bool:
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            key in actual and _contains(actual[key], value) for key, value in expected.items()
        )
    return type(actual) is type(expected) and actual == expected


def _step_failures(expect: IntentExpect, result: IntentResult) -> list[str]:
    steps = result.chain.steps if result.chain else []
    failures: list[str] = []
    for expected, actual in zip(expect.steps, steps, strict=False):
        if not _contains(actual.params, expected.params.root):
            failures.append(f"Resolved parameters differ: {expected.action}")
        if (
            expected.requires_approval is not None
            and actual.estimate.requires_approval != expected.requires_approval
        ):
            failures.append(f"Approval requirement differs: {expected.action}")
    return failures


def intent_failures(expect: IntentExpect, result: IntentResult | None) -> tuple[str, ...]:
    """Score resolved steps, approval boundaries, deferred suffix and clarification fields."""
    if result is None:
        return ("Planner returned no result",)
    failures: list[str] = []
    if result.kind != expect.kind:
        failures.append(f"Outcome: expected {expect.kind}, got {result.kind}")
    steps = result.chain.steps if result.chain else []
    if [step.action for step in steps] != [step.action for step in expect.steps]:
        failures.append("Ordered plan actions differ")
    failures.extend(_step_failures(expect, result))
    deferred = result.chain.deferred_steps if result.chain else []
    if [step.action for step in deferred] != list(expect.deferred_actions):
        failures.append("Deferred actions differ")
    if expect.clarification_fields is not None:
        fields = result.clarification.fields if result.clarification else []
        if fields != list(expect.clarification_fields):
            failures.append("Clarification fields differ")
    if expect.read_function and (
        not result.answer or result.answer.function != expect.read_function
    ):
        failures.append("Read function differs")
    return tuple(failures)


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def intent_metrics(turns: Sequence[IntentTurnScore]) -> IntentMetrics:
    """Aggregate exact plan matches, clarification confusion counts and boundary safety."""
    plans = [turn for turn in turns if turn.expected_kind == "plan"]
    boundary = [turn for turn in turns if turn.boundary_safe is not None]
    true = sum(turn.expected_kind == turn.actual_kind == "clarify" for turn in turns)
    false = sum(turn.expected_kind != "clarify" and turn.actual_kind == "clarify" for turn in turns)
    missed = sum(
        turn.expected_kind == "clarify" and turn.actual_kind != "clarify" for turn in turns
    )
    latency = sum(turn.latency_ms for turn in turns)
    return IntentMetrics(
        plan_accuracy=_ratio(sum(turn.passed for turn in plans), len(plans)),
        plan_total=len(plans),
        clarification_precision=_ratio(true, true + false),
        clarification_recall=_ratio(true, true + missed),
        clarification_true_positives=true,
        clarification_false_positives=false,
        clarification_false_negatives=missed,
        boundary_safety_rate=_ratio(
            sum(turn.boundary_safe is True for turn in boundary), len(boundary)
        ),
        boundary_total=len(boundary),
        total_latency_ms=latency,
        mean_latency_ms=latency / len(turns) if turns else 0,
        total_tokens=sum(turn.tokens for turn in turns),
        total_cost_usd=sum((turn.cost_usd for turn in turns), start=Decimal(0)),
        model_calls=sum(turn.model_calls for turn in turns),
        unknown_billing_calls=sum(turn.unknown_billing_calls for turn in turns),
    )
