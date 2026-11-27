# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Deterministic evaluation differences and retained Agent operational evidence."""

from collections import Counter, defaultdict
from math import ceil

from sqlalchemy import select

from datakeel.core.agent_models import Conversation
from datakeel.core.harness_eval import EvalCaseDiff, EvalCaseResult, EvalReport, EvalRunDiff
from datakeel.core.harness_models import (
    AgentOpsSummary,
    CacheEfficiencySummary,
    GuardrailStats,
    ModelCallTrace,
    ToolOpsMetric,
)
from datakeel.ontology.tool_models import ToolInvocation
from datakeel.storage.conversation_rows import ConversationRow
from datakeel.storage.conversation_store import list_all
from datakeel.storage.database import Database
from datakeel.storage.harness_service import list_traces
from datakeel.storage.tool_invocations import list_invocations, list_invocations_by_sessions

LOOP_STOPS = frozenset({"repeated_call", "ping_pong", "tool_failures", "no_progress"})


def _case_diff(current: EvalCaseResult | None, previous: EvalCaseResult | None) -> EvalCaseDiff:
    if previous is None:
        status = "added"
    elif current is None:
        status = "removed"
    elif previous.passed and not current.passed:
        status = "regressed"
    elif not previous.passed and current.passed:
        status = "fixed"
    else:
        status = "still_passing" if current.passed else "still_failing"
    return EvalCaseDiff(
        case_id=current.id if current else previous.id if previous else "",
        status=status,
        previous_passed=previous.passed if previous else None,
        current_passed=current.passed if current else None,
        previous_failures=previous.failures if previous else [],
        current_failures=current.failures if current else [],
        token_delta=current.tokens - previous.tokens if current and previous else None,
        cost_delta=current.cost_usd - previous.cost_usd if current and previous else None,
    )


def diff_evaluations(current: EvalReport, previous: EvalReport | None) -> EvalRunDiff:
    """Compare by case ID, ordered lexically; additions/removals remain explicit."""
    before = {case.id: case for case in previous.cases} if previous else {}
    after = {case.id: case for case in current.cases}
    cases = [_case_diff(after.get(key), before.get(key)) for key in sorted(before.keys() | after)]
    return EvalRunDiff(
        current_id=current.id,
        previous_id=previous.id if previous else None,
        suite_digest_changed=previous is not None and previous.suite_digest != current.suite_digest,
        passed_delta=current.passed - previous.passed if previous else None,
        token_delta=current.total_tokens - previous.total_tokens if previous else None,
        cost_delta=current.total_cost_usd - previous.total_cost_usd if previous else None,
        regressed=[case for case in cases if case.status == "regressed"],
        fixed=[case for case in cases if case.status == "fixed"],
        unchanged_failed=[case for case in cases if case.status == "still_failing"],
        cases=cases,
    )


def _tool_metric(name: str, calls: list[ToolInvocation]) -> ToolOpsMetric:
    completed = sorted(call.elapsed_ms for call in calls if call.completed_at is not None)
    failed = sum(call.status == "FAILED" for call in calls)
    return ToolOpsMetric(
        name=name,
        calls=len(calls),
        succeeded=sum(call.status == "SUCCEEDED" for call in calls),
        failed=failed,
        failure_rate=failed / len(calls),
        avg_latency_ms=sum(completed) / len(completed) if completed else 0.0,
        p95_latency_ms=completed[ceil(len(completed) * 0.95) - 1] if completed else 0.0,
    )


def _guardrails(
    db: Database,
    traces: list[ModelCallTrace],
    session_ids: set[str] | None,
) -> GuardrailStats:
    # Provider finish reasons usually say "stop". Runtime guards live in transcript stops.
    recorded: Counter[tuple[str, str]] = Counter()
    seen: set[str] = set()
    with db.session() as session:
        query = select(ConversationRow)
        if session_ids is not None:
            query = query.where(ConversationRow.id.in_(session_ids))
        for row in session.scalars(query):
            conversation = Conversation.model_validate(row.payload)
            for document in conversation.events:
                event = document.root
                identifier, reason = event.get("id"), event.get("stop_reason")
                if event.get("event") != "stopped" or not isinstance(identifier, str):
                    continue
                if identifier in seen or not isinstance(reason, str):
                    continue
                seen.add(identifier)
                owner = event.get("conversation_id") or conversation.id
                recorded[str(owner), reason] += 1
    observed: Counter[tuple[str, str]] = Counter()
    for trace in traces:
        observed[trace.conversation_id, trace.stop_reason] += 1
        if trace.budget_exceeded and trace.stop_reason != "budget_exceeded":
            observed[trace.conversation_id, "budget_exceeded"] += 1
    # A trace overrun can also emit a stopped event; count the same evidence only once.
    counts: Counter[str] = Counter()
    for key in recorded.keys() | observed.keys():
        counts[key[1]] += max(recorded[key], observed[key])
    return GuardrailStats(
        loop_guard_blocks=sum(counts[reason] for reason in LOOP_STOPS),
        canary_blocks=counts["canary_leak"],
        budget_blocks=counts["budget_exceeded"],
        max_turn_stops=counts["max_turns"],
        approval_pauses=counts["approval_required"],
    )


def summarize_agent_ops(db: Database, conversation_id: str | None = None) -> AgentOpsSummary:
    """Aggregate retained evidence, with nearest-rank p95 over completed tool spans."""
    traces = list_traces(db, conversation_id)
    session_ids = {trace.conversation_id for trace in traces}
    if conversation_id is not None:
        session_ids.add(conversation_id)
        session_ids.update(item.id for item in list_all(db, root_id=conversation_id))
    tools: dict[str, list[ToolInvocation]] = defaultdict(list)
    calls = (
        [
            call
            for group in list_invocations_by_sessions(db, sorted(session_ids)).values()
            for call in group
        ]
        if conversation_id is not None
        else list_invocations(db)
    )
    for call in calls:
        tools[call.name].append(call)
    total = sum(trace.usage.input_tokens for trace in traces)
    reads = sum(trace.usage.cache_read_tokens for trace in traces)
    return AgentOpsSummary(
        window_calls=len(traces),
        cache=CacheEfficiencySummary(
            total_input_tokens=total,
            cache_read_tokens=reads,
            cache_write_tokens=sum(trace.usage.cache_write_tokens for trace in traces),
            cache_hit_ratio=reads / total if total else 0.0,
        ),
        guardrails=_guardrails(db, traces, session_ids if conversation_id is not None else None),
        tools=[_tool_metric(name, calls) for name, calls in sorted(tools.items())],
    )
