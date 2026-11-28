# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Read a conversation's content-free execution hierarchy through its gateway policy."""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Literal

from pydantic import Field
from pydantic import ValidationError as SchemaError
from sqlalchemy import JSON, String, column, select, table

from datakeel.core.data_asset_models import AccessContext
from datakeel.core.errors import AuthorizationError, ExecutionError, NotFoundError, ValidationError
from datakeel.core.models import AssetRef, BoundaryModel, JsonDocument
from datakeel.harness.otel import execution_spans, load_groups
from datakeel.ontology.tool_models import ToolOutcome
from datakeel.storage.data_asset_access import require_access
from datakeel.storage.identity_sessions import session_actors

if TYPE_CHECKING:
    from collections.abc import Mapping

    from opentelemetry.trace import SpanContext

    from datakeel.mcp.options import GatewayOptions
    from datakeel.ontology.tool_models import ToolCallContext
    from datakeel.storage.database import Database


class TraceTreeParams(BoundaryModel):
    """Identify a single persisted conversation using its original ID."""

    conversation_id: str = Field(min_length=1, max_length=128)


class TraceLink(BoundaryModel):
    """Locate a span by its deterministic OTLP identifiers."""

    trace_id: str
    span_id: str

    @classmethod
    def from_context(cls, context: SpanContext) -> TraceLink:
        """Format the harness's hashed IDs as fixed-width lowercase hexadecimal."""
        return cls(trace_id=f"{context.trace_id:032x}", span_id=f"{context.span_id:016x}")


class TraceEvent(BoundaryModel):
    """Expose the category and instant of a recovery or incomplete tool event."""

    name: str
    timestamp_ns: int
    label: str | None


class TraceNode(TraceLink):
    """Expose measured spans and parent envelopes without arbitrary attribute maps."""

    kind: Literal["root", "agent", "model", "tool"]
    name: str
    label: str | None
    status: str | None
    error: str | None
    start_ns: int
    end_ns: int
    links: tuple[TraceLink, ...]
    events: tuple[TraceEvent, ...]
    children: tuple[TraceNode, ...]


class TraceTreeView(BoundaryModel):
    """Preserve each selected accounting group and the hierarchy within it."""

    roots: tuple[TraceNode, ...]


class _Unavailable(BoundaryModel):
    """Return an empty content object for a failed observation."""


class TraceTreeResult(BoundaryModel):
    """Advertise the typed observation within the gateway's standard outcome envelope."""

    name: Literal["get_trace_tree"] = "get_trace_tree"
    status: Literal["SUCCEEDED", "FAILED"]
    content: TraceTreeView | _Unavailable
    error: str | None
    invocation_id: str | None

    @classmethod
    def from_outcome(cls, outcome: ToolOutcome) -> TraceTreeResult:
        """Serialize only fields belonging to this read operation."""
        return cls(
            status=outcome.status,
            content=TraceTreeView.model_validate(outcome.content.root)
            if outcome.status == "SUCCEEDED"
            else _Unavailable(),
            error=outcome.error,
            invocation_id=outcome.invocation_id,
        )


def _label(attributes: Mapping[str, object]) -> str | None:
    for key in ("datakeel.tool.name", "datakeel.agent.name", "datakeel.audit.kind"):
        value = attributes.get(key)
        if isinstance(value, str):
            return value
    return None


class _ConversationScope(BoundaryModel):
    """Read only the primary key and the persisted workspace binding."""

    id: str
    dataset_id: str | None


def _authorize(
    db: Database, ids: set[str], actor: str, dataset_id: str | None, *, allow_orphans: bool = False
) -> None:
    if not ids:
        return
    identifiers = sorted(ids)
    if any(owner != actor for owner in session_actors(db, identifiers).values()):
        msg = "Conversation is unavailable in this gateway"
        raise AuthorizationError(msg)
    # The request-facing conversation reader locks and hydrates a complete transcript.
    key = column("id", String)
    workspace = column("payload", JSON)[("config", "dataset_id")].label("dataset_id")
    query = select(key, workspace).select_from(table("conversations")).where(key.in_(identifiers))
    with db.session() as session:
        scopes = [
            _ConversationScope.model_validate(row) for row in session.execute(query).mappings()
        ]
    if len(scopes) != len(ids) and (dataset_id is not None or not allow_orphans):
        msg = "Conversation is unavailable in this gateway"
        raise NotFoundError(msg)
    if dataset_id is not None and any(scope.dataset_id != dataset_id for scope in scopes):
        msg = "Conversation is outside the gateway dataset scope"
        raise AuthorizationError(msg)
    datasets = {scope.dataset_id for scope in scopes if scope.dataset_id is not None}
    require_access(
        db,
        tuple(AssetRef(asset_id=identifier) for identifier in sorted(datasets)),
        AccessContext(actor=actor, entry="mcp", scope="query"),
        record=False,
    )


def _roots(db: Database, conversation_id: str, actor: str, dataset_id: str | None) -> TraceTreeView:
    """Reuse the OTLP path's fact selection and span builder entirely in process."""
    _authorize(db, {conversation_id}, actor, dataset_id)
    groups = load_groups(db, conversation_id)
    ids: set[str] = set()
    for group in groups:
        # Accounting can link sessions outside the selected family, including legacy orphan IDs.
        ids.add(group.id)
        ids.update(model.conversation_id for model in group.models)
        ids.update(tool.session_id for tool in group.tools if tool.session_id is not None)
        ids.update(audit.session_id for audit in group.audits)
        for agent in (*group.agents, *group.linked_agents):
            ids.update((agent.id, agent.root_id))
            if agent.parent_id is not None:
                ids.add(agent.parent_id)
    _authorize(db, ids - {conversation_id}, actor, dataset_id, allow_orphans=True)

    roots: list[TraceNode] = []
    for group in groups:
        # The harness emits children before parents and cuts cyclic legacy parent edges.
        children: defaultdict[TraceLink, list[TraceNode]] = defaultdict(list)
        for span in execution_spans(group):
            ref = TraceLink.from_context(span.ref.context())
            status = span.attributes.get("datakeel.tool.status")
            node = TraceNode(
                trace_id=ref.trace_id,
                span_id=ref.span_id,
                kind=span.ref.kind,
                name=span.name,
                label=_label(span.attributes),
                status=status if isinstance(status, str) else None,
                error=span.error,
                start_ns=span.start,
                end_ns=span.end,
                links=tuple(TraceLink.from_context(link.context()) for link in span.links),
                events=tuple(
                    TraceEvent(name=e.name, timestamp_ns=e.timestamp, label=_label(e.attributes))
                    for e in span.events
                ),
                children=tuple(
                    sorted(children.pop(ref, ()), key=lambda n: (n.start_ns, n.span_id))
                ),
            )
            if span.parent is None:
                roots.append(node)
            else:
                children[TraceLink.from_context(span.parent.context())].append(node)
    return TraceTreeView(roots=tuple(roots))


def get_trace_tree(
    db: Database, arguments: JsonDocument, context: ToolCallContext, options: GatewayOptions
) -> ToolOutcome:
    """Authorize the selected facts before returning an explicitly projected, audited tree."""
    try:
        params = TraceTreeParams.model_validate(arguments.root)
    except SchemaError as error:
        msg = "Expected a conversation_id string of 1 to 128 characters"
        raise ValidationError(msg) from error
    try:
        view = _roots(db, params.conversation_id, context.actor, options.dataset_id)
        content = JsonDocument.model_validate(view.model_dump(mode="json"))
    except (AuthorizationError, NotFoundError) as error:
        msg = "Conversation is unavailable in this gateway scope"
        raise AuthorizationError(msg) from error
    except Exception as error:
        # Stored validation and driver errors can contain the original row or bound parameters.
        msg = "Could not read the execution tree"
        raise ExecutionError(msg) from error
    return ToolOutcome(name="get_trace_tree", status="SUCCEEDED", content=content)
