# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Decode the CLI's sanitized execution tree and compare fresh-process replays."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
    ExportTraceServiceResponse,
)
from opentelemetry.proto.trace.v1.trace_pb2 import Span, Status

from datakeel.agent.service import create_conversation, send_message
from datakeel.core.agent_models import ConversationCreate, MessageInput
from datakeel.storage.conversation_secrets import get_canary
from tests.delegation.test_parallel_delegation import SPECIALISTS, ConcurrentProvider
from tests.harness.test_otel_http import (
    Capture,
    Response,
    StartServer,
    configure,
    run_cli,
    seed_trace,
)
from tests.harness.test_trace_tree_fixtures import (
    History,
    configure_database,
    extraction_run,
    history,
    ns,
    snapshot,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    import pytest

    from datakeel.storage.database import Database

pytest_plugins = ("tests.harness.test_otel_http",)


def _id(raw: str) -> str:
    return "sha256:" + hashlib.sha256(raw.encode()).hexdigest()


def _attributes(record: Span | Span.Event) -> dict[str, object]:
    attributes: dict[str, object] = {}
    for attr in record.attributes:
        field = attr.value.WhichOneof("value")
        assert field is not None
        attributes[attr.key] = getattr(attr.value, field)
    return attributes


def _index(spans: Iterable[Span], key: str) -> dict[str, Span]:
    return {value: span for span in spans if isinstance(value := _attributes(span).get(key), str)}


def _export(capture: Capture, root: str) -> list[Span]:
    capture.bodies.clear()
    capture.paths.clear()
    result = run_cli("--conversation-id", root)
    assert result.returncode == 0, result.stderr
    assert capture.paths == ["/v1/traces"]
    spans = [
        span
        for body in capture.bodies
        for resource in ExportTraceServiceRequest.FromString(body).resource_spans
        for scope in resource.scope_spans
        for span in scope.spans
    ]
    assert result.stdout == f"{len(spans)} spans\n"
    return spans


def _assert_family(spans: list[Span], facts: History) -> None:
    (group,) = (span for span in spans if not span.parent_span_id)
    assert group.name == "datakeel.accounting_group"
    assert _attributes(group)["datakeel.accounting_conversation_id"] == _id(facts.root)
    assert all(span.trace_id == group.trace_id for span in spans)
    assert len({span.span_id for span in spans}) == len(spans)
    agents = _index((span for span in spans if span.name == "datakeel.agent"), "session.id")
    assert set(agents) == {_id(facts.root), _id(facts.analyst), _id(facts.reviewer)}
    parent = agents[_id(facts.root)]
    assert parent.parent_span_id == group.span_id
    tools = _index(spans, "datakeel.tool_invocation.id")
    assert set(tools) == {_id(tool) for tool in (*facts.delegates, facts.failed)}
    for child_id, delegate_id in zip((facts.analyst, facts.reviewer), facts.delegates, strict=True):
        child, delegate = agents[_id(child_id)], tools[_id(delegate_id)]
        assert child.parent_span_id == parent.span_id
        assert delegate.parent_span_id == parent.span_id
        assert _attributes(child)["datakeel.timing"] == "observed_activity_envelope"
        assert _attributes(child)["datakeel.depth"] == 1
        assert [(link.trace_id, link.span_id) for link in child.links] == [
            (group.trace_id, delegate.span_id)
        ]
    analyst, reviewer = agents[_id(facts.analyst)], agents[_id(facts.reviewer)]
    assert max(analyst.start_time_unix_nano, reviewer.start_time_unix_nano) < min(
        analyst.end_time_unix_nano,
        reviewer.end_time_unix_nano,
    )
    assert _attributes(analyst)["datakeel.agent.name"] == "catalog-analyst"
    assert _attributes(reviewer)["datakeel.agent.name"] == "evidence-reviewer"
    failed = tools[_id(facts.failed)]
    assert failed.parent_span_id == analyst.span_id
    assert (failed.start_time_unix_nano, failed.end_time_unix_nano) == (ns(6), ns(13))
    assert failed.status.code == Status.STATUS_CODE_ERROR
    assert _attributes(failed)["datakeel.tool.status"] == "FAILED"
    assert _attributes(failed)["datakeel.tool.elapsed_ms"] == 7000
    _assert_events(parent, reviewer, facts)


def _assert_events(parent: Span, reviewer: Span, facts: History) -> None:
    (started,) = (event for event in reviewer.events if event.name == "datakeel.tool.started")
    attributes = _attributes(started)
    assert started.time_unix_nano == ns(12)
    assert attributes["datakeel.tool_invocation.id"] == _id(facts.pending)
    assert attributes["datakeel.tool.status"] == "RUNNING"
    assert attributes["datakeel.incomplete"] is True
    assert "datakeel.tool.elapsed_ms" not in attributes
    (audit,) = (event for event in parent.events if event.name == "datakeel.audit")
    assert audit.time_unix_nano == ns(20)
    assert _attributes(audit)["datakeel.audit.id"] == _id(facts.audit)
    assert _attributes(audit)["datakeel.audit.kind"] == "RESUME_DENIED"
    assert all("duration" not in key and "wait" not in key for key in _attributes(audit))


def _assert_billing(spans: list[Span], facts: History) -> None:
    models = _index(spans, "datakeel.trace.id")
    agents = _index((span for span in spans if span.name == "datakeel.agent"), "session.id")
    assert set(models) == {_id(fact.id) for fact in facts.models}
    assert len([span for span in spans if "datakeel.trace.id" in _attributes(span)]) == len(models)
    for fact in facts.models:
        model = models[_id(fact.id)]
        attrs = _attributes(model)
        assert attrs["datakeel.billing_status"] == fact.billing_status
        assert attrs["datakeel.reservation.id"] == _id(fact.reservation_id)
        assert attrs["datakeel.price_version"] == fact.price_version
        assert attrs["datakeel.cost_usd"] == float(fact.cost_usd)
        assert attrs["datakeel.cost_nanos"] == int(fact.cost_usd * 1_000_000_000)
        assert attrs["datakeel.accounted_tokens"] == fact.accounted_tokens
        assert attrs["datakeel.timing"] == "estimated_from_settlement"
        assert model.end_time_unix_nano == int(fact.created_at.timestamp()) * 1_000_000_000
        assert model.start_time_unix_nano == model.end_time_unix_nano - 1_000_000_000
        if agent := agents.get(_id(fact.conversation_id)):
            assert model.parent_span_id == agent.span_id
        else:
            (group,) = (span for span in spans if not span.parent_span_id)
            assert model.parent_span_id == group.span_id
            assert attrs["datakeel.unknown_parent"] is True
        if fact.billing_status == "unknown":
            assert not any(key.startswith(("gen_ai.usage.", "llm.token_count.")) for key in attrs)
        else:
            assert attrs["gen_ai.usage.input_tokens"] == fact.usage.input_tokens
            assert attrs["gen_ai.usage.output_tokens"] == fact.usage.output_tokens
            assert attrs["gen_ai.usage.cache_read.input_tokens"] == fact.usage.cache_read_tokens
            assert attrs["gen_ai.usage.cache_write.input_tokens"] == fact.usage.cache_write_tokens
    for span in spans:
        if span not in models.values():
            assert not any(
                key.startswith(
                    (
                        "llm.",
                        "gen_ai.usage.",
                        "datakeel.billing",
                        "datakeel.cost",
                        "datakeel.accounted",
                        "datakeel.reservation",
                    )
                )
                for key in _attributes(span)
            )


def test_cli_replays_persisted_tree_and_preserves_execution_and_budgets(
    db: Database,
    start_server: StartServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both fixture dialects run a real CLI twice against the same durable evidence."""
    configure_database(db, monkeypatch)
    capture, endpoint = start_server([Response()])
    configure(monkeypatch, endpoint)
    monkeypatch.setenv("OTEL_RESOURCE_ATTRIBUTES", "private.fixture=private-environment-secret")
    facts = history(db)
    before = snapshot(db)
    spans = _export(capture, facts.root)
    _assert_family(spans, facts)
    _assert_billing(spans, facts)
    for secret in (*facts.secrets, "sentinel-header"):
        assert secret.encode() not in b"".join(capture.bodies)
    replay = _export(capture, facts.root)
    assert sorted(replay, key=lambda s: s.span_id) == sorted(spans, key=lambda s: s.span_id)
    assert snapshot(db) == before


def test_cli_reports_rejected_batch_without_success_count(
    db: Database,
    start_server: StartServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Collector rejection reaches the real command's exit status."""
    configure_database(db, monkeypatch)
    rejection = ExportTraceServiceResponse()
    rejection.partial_success.rejected_spans = 1
    capture, endpoint = start_server([Response(body=rejection.SerializeToString())])
    configure(monkeypatch, endpoint)
    seed_trace(db)
    result = run_cli()
    assert result.returncode != 0
    assert "OTLP export failed" in result.stderr
    assert "spans" not in result.stdout
    assert capture.paths == ["/v1/traces"]


def test_cli_keeps_extraction_and_transcription_in_one_run(
    db: Database, start_server: StartServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both worker stages preserve their observations and billing owner across OTLP/HTTP."""
    configure_database(db, monkeypatch)
    capture, endpoint = start_server([Response()])
    configure(monkeypatch, endpoint)
    run = extraction_run(db)
    spans = _export(capture, run)
    (root,) = (span for span in spans if not span.parent_span_id)
    assert len(spans) == 3
    assert _attributes(root)["datakeel.accounting_conversation_id"] == _id(run)
    calls = _index(spans, "datakeel.call_type")
    assert set(calls) == {"extraction", "transcription"}
    for call in calls.values():
        assert (call.trace_id, call.parent_span_id) == (root.trace_id, root.span_id)
        attrs = _attributes(call)
        assert attrs["datakeel.run.id"] == _id(run)
        assert "session.id" not in attrs
        assert attrs["datakeel.billing_status"] == "unknown"
        assert attrs["gen_ai.usage.input_tokens"] == 7
        assert attrs["gen_ai.usage.output_tokens"] == 1
        assert attrs["datakeel.accounted_tokens"] == 8


def test_cli_exports_overlapping_specialists_from_the_parallel_dispatcher(
    db: Database, start_server: StartServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A barrier inside the offline provider requires both real child graphs to be running."""
    configure_database(db, monkeypatch)
    conversation = create_conversation(db, ConversationCreate())
    canary = get_canary(db, conversation.id)
    provider = ConcurrentProvider(leak=canary)
    provider.release.set()
    request = MessageInput(content="Inspect", mode="agent")
    list(send_message(db, conversation.id, request, provider=provider))
    assert len(provider.completed) == 2
    capture, endpoint = start_server([Response()])
    configure(monkeypatch, endpoint)
    spans = _export(capture, conversation.id)
    agents = _index(spans, "datakeel.agent.name")
    parent, left, right = (agents[name] for name in ("main", *SPECIALISTS))
    assert left.parent_span_id == right.parent_span_id == parent.span_id
    assert max(left.start_time_unix_nano, right.start_time_unix_nano) < min(
        left.end_time_unix_nano, right.end_time_unix_nano
    )
    delegates = [
        span for span in spans if _attributes(span).get("datakeel.tool.name") == "delegate_agent"
    ]
    assert len(delegates) == 2
    assert {link.span_id for agent in (left, right) for link in agent.links} == {
        tool.span_id for tool in delegates
    }
    assert sum(tool.status.code == Status.STATUS_CODE_ERROR for tool in delegates) == 1
    assert canary.encode() not in b"".join(capture.bodies)
