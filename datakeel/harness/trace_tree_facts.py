# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Select durable execution facts for one export without acquiring response ownership."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, get_args

from sqlalchemy import bindparam, text

from datakeel.core.harness_models import ModelCallTrace
from datakeel.core.models import BoundaryModel
from datakeel.storage.conversation_authorization import REPLAN_DENIAL_AUDIT_ID
from datakeel.storage.conversation_store import list_all
from datakeel.storage.database import Database
from datakeel.storage.harness_service import list_traces
from datakeel.storage.tool_invocations import (
    invocation_identity,
    list_invocations,
    list_invocations_by_sessions,
)

AuditKind = Literal[
    "RESUME_AUTHORIZED",
    "RESUME_DENIED",
    "REJECTED_REPLAN",
    "REJECTED_REPLAN_DENIED",
    "INTERRUPT_INVALIDATED",
]


class AgentFact(BoundaryModel):
    """Project a persisted session's identity and creation, without its transcript."""

    id: str
    parent_id: str | None
    root_id: str
    agent_name: str
    agent_path: str
    depth: int
    parent_tool_call_id: str | None
    created_at: datetime


class ToolFact(BoundaryModel):
    """Retain measured dispatch facts and discard all arguments, results and error text."""

    id: str
    session_id: str | None
    name: str
    status: Literal["RUNNING", "SUCCEEDED", "FAILED"]
    started_at: datetime
    completed_at: datetime | None
    elapsed_ms: float | None


class AuditFact(BoundaryModel):
    """Retain a timestamped recovery decision and its durable identity."""

    id: str
    session_id: str
    kind: AuditKind
    created_at: datetime


class TraceGroup(BoundaryModel):
    """Group retained measurements by accounting identity or a single unscoped tool."""

    id: str
    unscoped: bool = False
    agents: tuple[AgentFact, ...] = ()
    linked_agents: tuple[AgentFact, ...] = ()
    models: tuple[ModelCallTrace, ...] = ()
    tools: tuple[ToolFact, ...] = ()
    audits: tuple[AuditFact, ...] = ()


@dataclass
class _Group:
    agents: list[AgentFact] = field(default_factory=list[AgentFact])
    linked_agents: dict[str, AgentFact] = field(default_factory=dict[str, AgentFact])
    models: list[ModelCallTrace] = field(default_factory=list[ModelCallTrace])
    tools: list[ToolFact] = field(default_factory=list[ToolFact])
    audits: list[AuditFact] = field(default_factory=list[AuditFact])

    def freeze(self, group_id: str) -> TraceGroup:
        return TraceGroup(
            id=group_id,
            agents=tuple(self.agents),
            linked_agents=tuple(self.linked_agents.values()),
            models=tuple(self.models),
            tools=tuple(self.tools),
            audits=tuple(self.audits),
        )


def _agents(db: Database, scope: str | None) -> list[AgentFact]:
    return [
        AgentFact(
            id=session.id,
            parent_id=session.parent_conversation_id,
            root_id=session.root_conversation_id or session.id,
            agent_name=session.agent_name,
            agent_path=session.agent_path,
            depth=session.depth,
            parent_tool_call_id=session.parent_tool_call_id,
            created_at=session.created_at,
        )
        for session in list_all(db, root_id=scope, include_children=True)
        if session.id != REPLAN_DENIAL_AUDIT_ID
    ]


def _ancestors(db: Database, scope: str | None, selected: list[AgentFact]) -> list[AgentFact]:
    child = next((agent for agent in selected if agent.id == scope), None)
    if child is None or child.parent_id is None or child.root_id == scope:
        return []
    family = {agent.id: agent for agent in _agents(db, child.root_id)}
    seen = {agent.id for agent in selected}
    ancestors: list[AgentFact] = []
    while child.parent_id in family and child.parent_id not in seen:
        child = family[child.parent_id]
        ancestors.append(child)
        seen.add(child.id)
    return ancestors


def _tools(db: Database, sessions: set[str] | None) -> list[ToolFact]:
    if sessions is None:
        tools = list_invocations(db)
    else:
        by_session = list_invocations_by_sessions(db, sorted(sessions))
        tools = [tool for items in by_session.values() for tool in items]
    return [
        ToolFact(
            id=tool.id,
            session_id=tool.session_id,
            name=tool.name,
            status=tool.status,
            started_at=tool.started_at,
            completed_at=tool.completed_at,
            elapsed_ms=tool.elapsed_ms if tool.completed_at is not None else None,
        )
        for tool in tools
    ]


def _context_tools(
    db: Database, selected: list[AgentFact], ancestors: list[AgentFact]
) -> list[ToolFact]:
    parents = {agent.id for agent in ancestors}
    triggers = {
        (child.parent_id, invocation_identity(child.parent_id, child.parent_tool_call_id))
        for child in (*selected, *ancestors)
        if child.parent_id in parents and child.parent_tool_call_id is not None
    }
    return [
        tool
        for tool in _tools(db, parents)
        if tool.name == "delegate_agent" and (tool.session_id, tool.id) in triggers
    ]


def _audits(db: Database, sessions: set[str] | None) -> list[AuditFact]:
    # The request-facing list_audit locks the conversation FOR UPDATE. This narrow
    # read works in a PostgreSQL read-only transaction and never fetches free text.
    query = (
        "SELECT id, conversation_id AS session_id, kind, created_at "
        "FROM conversation_audit WHERE kind IN :kinds"
    )
    if sessions is not None:
        query += " AND conversation_id IN :sessions"
    statement = text(query + " ORDER BY created_at, id").bindparams(
        bindparam("kinds", value=get_args(AuditKind), expanding=True)
    )
    if sessions is not None:
        statement = statement.bindparams(
            bindparam("sessions", value=sorted(sessions), expanding=True)
        )
    with db.session() as session:
        return [AuditFact.model_validate(row) for row in session.execute(statement).mappings()]


def _group_models(
    db: Database,
    scope: str | None,
    models: list[ModelCallTrace],
    agents: list[AgentFact],
    groups: defaultdict[str, _Group],
) -> set[str]:
    session_calls = {"conversation", "intent_classifier"}
    known = {agent.id: agent for agent in agents}
    sessions = {model.conversation_id for model in models if model.call_type in session_calls}
    missing = sessions.difference(known)
    if scope is not None and missing:
        # The accounting filter can select calls outside its family. Resolve all
        # of their session identities together, without broadening tool selection.
        known.update((agent.id, agent) for agent in _agents(db, None) if agent.id in missing)
    linked_families: set[str] = set()
    for model in models:
        owner = model.accounting_conversation_id or model.conversation_id
        group = groups[owner]
        group.models.append(model)
        agent = known.get(model.conversation_id)
        if model.call_type in session_calls and agent is not None and agent.root_id != owner:
            group.linked_agents[agent.id] = agent
            linked_families.add(agent.root_id)
    return linked_families


def load_groups(db: Database, conversation_id: str | None = None) -> tuple[TraceGroup, ...]:
    """Read each selected model, tool and recovery event once, including tool-only families."""
    models = list_traces(db, conversation_id)
    agents = _agents(db, conversation_id)
    # A model's billing owner does not assign other tools in an orphan session
    # to that account. Only the persisted family can establish such membership.
    owners = {agent.id: agent.root_id for agent in agents}
    sessions = None if conversation_id is None else {conversation_id, *owners}
    selected_tools = _tools(db, sessions)
    ancestors = _ancestors(db, conversation_id, agents)
    if ancestors:
        selected_tools.extend(_context_tools(db, agents, ancestors))
        agents.extend(ancestors)
        owners.update((ancestor.id, ancestor.root_id) for ancestor in ancestors)
    unscoped: list[TraceGroup] = []
    groups: defaultdict[str, _Group] = defaultdict(_Group)
    linked_families = _group_models(db, conversation_id, models, agents, groups)
    for tool in selected_tools:
        if tool.session_id is None:
            unscoped.append(TraceGroup(id=tool.id, unscoped=True, tools=(tool,)))
        else:
            groups[owners.get(tool.session_id, tool.session_id)].tools.append(tool)
    for audit in _audits(db, sessions):
        groups[owners.get(audit.session_id, audit.session_id)].audits.append(audit)
    # A child creation itself records a specialist dispatch, even if it crashed
    # before its first call. An unused, newly created root alone is not a run.
    active = set(groups) | linked_families | {a.root_id for a in agents if a.parent_id is not None}
    for agent in agents:
        if agent.root_id in active:
            groups[agent.root_id].agents.append(agent)
    return (*[groups[key].freeze(key) for key in sorted(groups)], *unscoped)
