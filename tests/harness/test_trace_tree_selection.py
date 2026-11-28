# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Verify export filtering respects independent session, accounting and dispatch identities."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from datakeel.core.agent_models import Conversation, ConversationCreate, MessageInput
from datakeel.core.harness_models import BudgetRequest, TokenUsage, TraceInput
from datakeel.core.models import new_id
from datakeel.harness.service import reserve, settle
from datakeel.harness.trace_tree import execution_spans
from datakeel.harness.trace_tree_facts import load_groups
from datakeel.ontology.tool_models import ToolCallContext, ToolInvocationStart
from datakeel.storage import conversation_store
from datakeel.storage.tool_invocations import begin_invocation, invocation_identity
from tests.harness.test_trace_tree_fixtures import history

if TYPE_CHECKING:
    from datakeel.storage.database import Database


def _session(db: Database, *, parent: str | None = None, root: str | None = None) -> Conversation:
    return conversation_store.store(
        db,
        Conversation(
            id=new_id(),
            config=ConversationCreate(),
            parent_conversation_id=parent,
            root_conversation_id=root,
            parent_tool_call_id=new_id() if parent is not None else None,
        ),
    )


def _pending(
    db: Database,
    session_id: str | None,
    *,
    identifier: str | None = None,
    name: str = "list_datasets",
) -> str:
    return begin_invocation(
        db,
        ToolInvocationStart(
            name=name,
            context=ToolCallContext(session_id=session_id),
            arguments_digest="unused",
            argument_keys=[],
            asset_refs=[],
            identifier=identifier,
        ),
    )


def _bill(db: Database, owner: str | None, session_id: str) -> str:
    reservation = reserve(
        db,
        BudgetRequest(
            conversation_id=owner or session_id,
            model="fake-script",
            input_tokens=0,
            max_output_tokens=1,
        ),
    )
    trace = TraceInput(
        conversation_id=session_id,
        accounting_conversation_id=owner,
        model="fake-script",
        turn=1,
        provider="fake",
        usage=TokenUsage(output_tokens=1),
        segments=[],
        latency_ms=2,
        stop_reason="stop",
        tool_calls=0,
    )
    return settle(db, reservation.id, trace).id


def test_tool_only_family_keeps_idle_specialist_and_omits_unused_roots(db: Database) -> None:
    """A dispatch is evidence even when no model has settled in this family."""
    root, unused = _session(db), _session(db)
    child = _session(db, parent=root.id, root=root.id)
    tool_id = _pending(db, root.id)
    assert load_groups(db, unused.id) == ()
    (group,) = load_groups(db)
    assert group.id == root.id
    assert {agent.id for agent in group.agents} == {root.id, child.id}
    assert group.models == ()
    (tool,) = group.tools
    assert (tool.id, tool.status, tool.completed_at, tool.elapsed_ms) == (
        tool_id,
        "RUNNING",
        None,
        None,
    )


def test_child_filter_keeps_only_ancestry_and_its_triggering_dispatches(db: Database) -> None:
    """The filter keeps even nested delegation context without sibling or ancestor billing."""
    facts = history(db)
    (child_group,) = load_groups(db, facts.analyst)
    assert child_group.id == facts.root
    assert {a.id for a in child_group.agents} == {facts.root, facts.analyst}
    assert {t.id for t in child_group.tools} == {facts.delegates[0], facts.failed}
    assert [m.id for m in child_group.models] == [facts.models[1].id]
    assert not child_group.audits
    grandchild = _session(db, parent=facts.analyst, root=facts.root)
    delegate = _pending(
        db,
        facts.analyst,
        identifier=invocation_identity(facts.analyst, grandchild.parent_tool_call_id),
        name="delegate_agent",
    )
    (nested,) = load_groups(db, grandchild.id)
    assert {a.id for a in nested.agents} == {facts.root, facts.analyst, grandchild.id}
    assert {t.id for t in nested.tools} == {facts.delegates[0], delegate}
    grandchild_span = next(span for span in execution_spans(nested) if span.ref.id == grandchild.id)
    assert grandchild_span.attributes["datakeel.parent_tool_invocation.id"] == (
        "sha256:" + hashlib.sha256(delegate.encode()).hexdigest()
    )
    assert not grandchild_span.links
    assert not nested.models
    assert not nested.audits


def test_sessionless_invocation_cannot_collide_with_accounting_root(db: Database) -> None:
    """Even an identical source ID yields independent trace and span contexts."""
    root = _session(db)
    _pending(db, root.id)
    _pending(db, None, identifier=root.id)
    account, standalone = load_groups(db)
    assert account.id == standalone.id == root.id
    assert not account.unscoped
    assert standalone.unscoped
    assert not standalone.agents
    assert load_groups(db, root.id) == (account,)
    account_spans, standalone_spans = (
        tuple(execution_spans(account)),
        tuple(execution_spans(standalone)),
    )
    account_context = account_spans[-1].ref.context()
    context = standalone_spans[-1].ref.context()
    assert account_context.trace_id != context.trace_id
    assert account_context.span_id != context.span_id
    assert standalone_spans[-1].events[0].attributes["datakeel.unknown_parent"] is True


def test_billing_rows_cannot_assign_an_orphan_tool_to_either_account(db: Database) -> None:
    """Scopes may overlap in old accounting facts while tool ownership remains unknown."""
    session = new_id()
    accounts = [new_id(), new_id()]
    calls = [_bill(db, account, session) for account in accounts]
    tool_id = _pending(db, session)
    everything = {group.id: group for group in load_groups(db)}
    orphan = everything[session]
    assert not orphan.models
    assert not orphan.agents
    assert [tool.id for tool in orphan.tools] == [tool_id]
    assert {group.id: group for group in load_groups(db, session)} == everything
    for account, call_id in zip(accounts, calls, strict=True):
        (group,) = load_groups(db, account)
        assert group == everything[account]
        assert not group.agents
        assert not group.tools
        assert [model.id for model in group.models] == [call_id]
        model, root = execution_spans(group)
        assert model.attributes["datakeel.unknown_parent"] is True
        assert model.parent == root.ref


def test_missing_parent_row_is_explicit_and_unrelated_agent_is_excluded(db: Database) -> None:
    """A stored child with no retained ancestor does not borrow a coincident session."""
    unused = _session(db)
    missing, group_id = new_id(), new_id()
    child = _session(db, parent=missing, root=group_id)
    _pending(db, child.id)
    (group,) = load_groups(db, child.id)
    assert group.id == group_id
    assert [agent.id for agent in group.agents] == [child.id]
    assert load_groups(db, unused.id) == ()
    agent, root = execution_spans(group)
    assert agent.parent == root.ref
    assert agent.attributes["datakeel.unknown_parent"] is True
    assert not agent.links


def test_cross_account_call_links_retained_session_without_charging_its_family(
    db: Database,
) -> None:
    """The ledger remains authoritative even when session and accounting roots differ."""
    account = new_id()
    agent, unrelated = _session(db), _session(db)
    call_id = _bill(db, account, agent.id)
    _bill(db, unrelated.id, unrelated.id)
    groups = {group.id: group for group in load_groups(db)}
    family, billed = groups[agent.id], groups[account]
    assert not family.models
    assert [f.id for f in family.agents] == [agent.id]
    assert [m.id for m in billed.models] == [call_id]
    assert not billed.agents
    assert billed.linked_agents == family.agents
    (filtered,) = load_groups(db, account)
    assert filtered == billed
    model, account_root = execution_spans(filtered)
    target, _ = execution_spans(family)
    assert model.parent == account_root.ref
    assert model.links == (target.ref,)
    assert "datakeel.unknown_parent" not in model.attributes
    assert model.ref.context().trace_id != target.ref.context().trace_id


def test_legacy_child_billing_links_its_real_agent_in_another_trace(db: Database) -> None:
    """A legacy call falls back to its child ID for billing and links the retained family."""
    root = _session(db)
    child = _session(db, parent=root.id, root=root.id)
    sibling = _session(db, parent=root.id, root=root.id)
    _pending(db, sibling.id)
    _bill(db, root.id, sibling.id)
    call_id = _bill(db, None, child.id)
    selected = {group.id: group for group in load_groups(db, child.id)}
    family, billed = selected[root.id], selected[child.id]
    assert {agent.id for agent in family.agents} == {root.id, child.id}
    assert not family.models
    assert not family.tools
    assert [m.id for m in billed.models] == [call_id]
    model, _ = execution_spans(billed)
    target = next(span for span in execution_spans(family) if span.ref.id == child.id)
    assert model.links == (target.ref,)


def test_uuid_shaped_lease_in_external_identifiers_is_fingerprinted(db: Database) -> None:
    """A client can supply a real UUID secret where an external session or call ID is expected."""
    owner = _session(db)
    lease = conversation_store.begin(db, owner.id, MessageInput(content="local fixture"))
    _pending(db, lease.token, identifier=lease.token)
    (group,) = load_groups(db, lease.token)
    (root,) = execution_spans(group)
    (event,) = root.events
    expected = "sha256:" + hashlib.sha256(lease.token.encode()).hexdigest()
    assert root.attributes["datakeel.accounting_conversation_id"] == expected
    assert event.attributes["session.id"] == expected
    assert event.attributes["datakeel.tool_invocation.id"] == expected
    assert lease.token not in repr((root.attributes, event.attributes, root.name, event.name))
