# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Build execution trees from durable identities and recorded activity bounds."""

from __future__ import annotations

from collections import defaultdict
from contextlib import suppress
from dataclasses import dataclass, field
from graphlib import CycleError, TopologicalSorter
from typing import TYPE_CHECKING

from datakeel.harness.otel_attributes import agent_name, agent_path, model_span, tool_name
from datakeel.harness.otel_spans import SpanEvent, SpanRef, TraceSpan, safe_id, unix_ns
from datakeel.storage.tool_invocations import invocation_identity

if TYPE_CHECKING:
    from collections.abc import Iterator

    from datakeel.core.harness_models import ModelCallTrace
    from datakeel.harness.otel_spans import AttributeValue
    from datakeel.harness.trace_tree_facts import AgentFact, ToolFact, TraceGroup


@dataclass
class _Envelope:
    """Accumulate only the timestamps evidenced by members of this subtree."""

    bounds: tuple[int, int] | None = None
    events: list[SpanEvent] = field(default_factory=list[SpanEvent])

    def include(self, start: int, end: int) -> None:
        if self.bounds is not None:
            start, end = min(start, self.bounds[0]), max(end, self.bounds[1])
        self.bounds = (start, end)

    def add_event(self, event: SpanEvent) -> None:
        self.events.append(event)
        self.include(event.timestamp, event.timestamp)

    def build(
        self,
        ref: SpanRef,
        parent: SpanRef | None,
        attributes: dict[str, AttributeValue],
        links: tuple[SpanRef, ...] = (),
    ) -> TraceSpan:
        if self.bounds is None:
            msg = "An activity envelope requires a recorded timestamp"
            raise ValueError(msg)
        return TraceSpan(
            ref=ref,
            name="datakeel.agent" if parent else "datakeel.accounting_group",
            parent=parent,
            start=self.bounds[0],
            end=self.bounds[1],
            links=links,
            events=tuple(sorted(self.events, key=lambda event: event.timestamp)),
            attributes={**attributes, "datakeel.timing": "observed_activity_envelope"},
        )


def _agent_order(agents: dict[str, AgentFact]) -> Iterator[tuple[AgentFact, str | None]]:
    # Visit leaves first so parent envelopes include descendants. Cutting only the
    # cyclic edges preserves valid descendants of malformed legacy sessions.
    graph: TopologicalSorter[str] = TopologicalSorter()
    for agent in agents.values():
        graph.add(agent.id)
        if agent.parent_id in agents:
            graph.add(agent.parent_id, agent.id)
    with suppress(CycleError):  # Acyclic branches are still available through get_ready().
        graph.prepare()
    remaining = dict(agents)
    while graph.is_active():
        ready = graph.get_ready()
        for identifier in ready:
            agent = remaining.pop(identifier)
            yield agent, agent.parent_id
        graph.done(*ready)
    for agent in remaining.values():
        yield agent, None


def _tool_attributes(tool: ToolFact) -> dict[str, AttributeValue]:
    attrs: dict[str, AttributeValue] = {
        "datakeel.tool_invocation.id": safe_id(tool.id),
        "datakeel.tool.name": tool_name(tool.name),
        "datakeel.tool.status": tool.status,
    }
    if tool.session_id is not None:
        attrs["session.id"] = safe_id(tool.session_id)
    return attrs


class _ExecutionTree:
    def __init__(self, group: TraceGroup) -> None:
        self.group = group
        # Keep sessionless tools disjoint from accounting identifiers, even if a
        # client happens to supply a session ID identical to an invocation ID.
        namespace = "unscoped-tool/" if group.unscoped else "accounting/"
        self.root = SpanRef(group=namespace + group.id, kind="root", id=group.id)
        self.agents = {agent.id: agent for agent in group.agents}
        self.refs = {
            key: SpanRef(group=self.root.group, kind="agent", id=key) for key in self.agents
        }
        self.linked_agents = {
            agent.id: SpanRef(group="accounting/" + agent.root_id, kind="agent", id=agent.id)
            for agent in group.linked_agents
        }
        self.envelopes: defaultdict[SpanRef, _Envelope] = defaultdict(_Envelope)
        self.delegations = {tool.id: tool for tool in group.tools if tool.name == "delegate_agent"}

    def _tools(self) -> Iterator[TraceSpan]:
        # Storage orders by dispatch time. Break ties for repeatable event arrays.
        for tool in sorted(self.group.tools, key=lambda item: (item.started_at, item.id)):
            parent = self.refs.get(tool.session_id or "", self.root)
            attrs = _tool_attributes(tool)
            if parent == self.root:
                attrs["datakeel.unknown_parent"] = True
            start = unix_ns(tool.started_at)
            if tool.completed_at is None or tool.status == "RUNNING":
                self.envelopes[parent].add_event(
                    SpanEvent(
                        name="datakeel.tool.started",
                        timestamp=start,
                        attributes={**attrs, "datakeel.incomplete": True},
                    )
                )
                continue
            if tool.elapsed_ms is not None:
                attrs["datakeel.tool.elapsed_ms"] = tool.elapsed_ms
            span = TraceSpan(
                ref=SpanRef(group=self.root.group, kind="tool", id=tool.id),
                name="datakeel.tool",
                parent=parent,
                start=start,
                end=unix_ns(tool.completed_at),
                error="tool_failure" if tool.status == "FAILED" else None,
                attributes={**attrs, "openinference.span.kind": "TOOL"},
            )
            self.envelopes[parent].include(span.start, span.end)
            yield span

    def _agent(self, agent: AgentFact, parent: SpanRef) -> TraceSpan:
        ref = self.refs[agent.id]
        created = unix_ns(agent.created_at)
        self.envelopes[ref].include(created, created)
        attrs: dict[str, AttributeValue] = {
            "openinference.span.kind": "AGENT",
            "session.id": safe_id(agent.id),
            "datakeel.agent.name": agent_name(agent.agent_name),
            "datakeel.agent_path": agent_path(agent.agent_path),
            "datakeel.depth": agent.depth,
        }
        if parent == self.root and (agent.parent_id or agent.root_id != agent.id or agent.depth):
            attrs["datakeel.unknown_parent"] = True
        links: tuple[SpanRef, ...] = ()
        if agent.parent_tool_call_id is not None:
            attrs["datakeel.parent_tool_call_id"] = safe_id(agent.parent_tool_call_id)
            key = invocation_identity(agent.parent_id, agent.parent_tool_call_id)
            tool = self.delegations.get(key)
            if tool and parent != self.root and tool.session_id == agent.parent_id:
                attrs["datakeel.parent_tool_invocation.id"] = safe_id(tool.id)
                if tool.completed_at is not None and tool.status != "RUNNING":
                    links = (SpanRef(group=ref.group, kind="tool", id=tool.id),)
            else:
                attrs["datakeel.parent_tool_unresolved"] = True
        return self.envelopes[ref].build(ref, parent, attrs, links)

    def _model(self, model: ModelCallTrace) -> TraceSpan:
        if model.call_type in {"conversation", "intent_classifier"}:
            if parent := self.refs.get(model.conversation_id):
                return model_span(model, parent)
            if linked := self.linked_agents.get(model.conversation_id):
                return model_span(model, self.root, links=(linked,))
        return model_span(model, self.root, unknown_parent=True)

    def spans(self) -> Iterator[TraceSpan]:
        for model in self.group.models:
            span = self._model(model)
            parent = span.parent or self.root
            self.envelopes[parent].include(span.start, span.end)
            yield span
        yield from self._tools()
        for audit in self.group.audits:
            owner = self.refs.get(audit.session_id, self.root)
            attrs: dict[str, AttributeValue] = {
                "datakeel.audit.id": safe_id(audit.id),
                "datakeel.audit.kind": audit.kind,
            }
            if owner == self.root:
                attrs["datakeel.unknown_parent"] = True
                attrs["session.id"] = safe_id(audit.session_id)
            self.envelopes[owner].add_event(
                SpanEvent(
                    name="datakeel.audit", timestamp=unix_ns(audit.created_at), attributes=attrs
                )
            )
        for agent, parent_id in _agent_order(self.agents):
            parent = self.refs.get(parent_id or "", self.root)
            span = self._agent(agent, parent)
            self.envelopes[parent].include(span.start, span.end)
            yield span
        root_attrs: dict[str, AttributeValue] = {"openinference.span.kind": "CHAIN"}
        if self.group.unscoped:
            root_attrs["datakeel.unknown_parent"] = True
        else:
            root_attrs["datakeel.accounting_conversation_id"] = safe_id(self.group.id)
        yield self.envelopes[self.root].build(self.root, None, root_attrs)


def execution_spans(group: TraceGroup) -> Iterator[TraceSpan]:
    """Yield each selected call once, then its content-free activity envelopes."""
    yield from _ExecutionTree(group).spans()
