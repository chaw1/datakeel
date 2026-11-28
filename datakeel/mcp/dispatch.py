# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Translate protocol context and results around the shared audited tool dispatcher."""

import logging
from collections.abc import Sequence

from anyio import to_thread
from fastmcp import Context
from fastmcp.tools import ToolResult

from datakeel.core.agent_models import ToolDefinition
from datakeel.core.errors import AuthorizationError
from datakeel.core.models import JsonDocument
from datakeel.mcp.evidence_refs import evidence_ref_error, evidence_ref_result
from datakeel.mcp.local_tools import LOCAL_TOOL_NAMES, invoke_local_tool
from datakeel.mcp.options import GatewayOptions
from datakeel.mcp.scope import rejected_call, scoped_arguments
from datakeel.mcp.scoped_datasets import invoke_scoped_datasets
from datakeel.mcp.trace_tree_tool import TraceTreeResult
from datakeel.ontology.tool_models import ToolCallContext, ToolOutcome
from datakeel.ontology.tooling import invoke_tool
from datakeel.storage.database import Database

logger = logging.getLogger(__name__)


def caller_context(context: Context) -> ToolCallContext:
    """Use protocol attribution while keeping the platform actor fixed to local."""
    request = context.request_context
    if request is None:
        return ToolCallContext(agent_id="mcp")
    client = request.session.client_params
    agent = client.client_info.name if client is not None else context.client_id or "mcp"
    return ToolCallContext(agent_id=agent[:128], session_id=context.session_id[:128])


async def dispatch(
    db: Database,
    name: str,
    arguments: JsonDocument,
    context: Context,
    catalog: Sequence[ToolDefinition],
    options: GatewayOptions | None = None,
) -> ToolResult:
    """Audit schema failures and business outcomes through the single domain entry point."""
    try:
        outcome = await to_thread.run_sync(
            _invoke,
            db,
            name,
            arguments,
            caller_context(context),
            catalog,
            options or GatewayOptions(),
        )
        if name == "find_evidence_refs":
            return evidence_ref_result(outcome)
        return _result(outcome)
    except Exception:
        if name == "get_trace_tree":
            # Even audit-storage failures may contain raw SQL parameters.
            return _result(ToolOutcome(name=name, status="FAILED", error="Trace tree unavailable"))
        if name != "find_evidence_refs":
            raise
        logger.exception("Evidence discovery failed")
        return evidence_ref_error()


def _invoke(
    db: Database,
    name: str,
    arguments: JsonDocument,
    caller: ToolCallContext,
    catalog: Sequence[ToolDefinition],
    policy: GatewayOptions,
) -> ToolOutcome:
    try:
        bound = scoped_arguments(name, arguments, catalog, policy)
    except AuthorizationError as error:
        return rejected_call(db, name, arguments, caller, str(error))
    if policy.dataset_id is not None and name == "list_datasets":
        return invoke_scoped_datasets(db, bound, caller)
    if name in LOCAL_TOOL_NAMES:
        # Trace authorization checks persisted ownership against the server's policy.
        inputs = arguments if name == "get_trace_tree" else bound
        return invoke_local_tool(db, name, inputs, caller, catalog, policy)
    return invoke_tool(db, name, bound, caller, entry="mcp")


def _result(outcome: ToolOutcome) -> ToolResult:
    body = TraceTreeResult.from_outcome(outcome) if outcome.name == "get_trace_tree" else outcome
    return ToolResult(
        content=body.model_dump_json(),
        structured_content=body.model_dump(mode="json"),
        is_error=outcome.status == "FAILED",
    )
