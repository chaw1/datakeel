# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Translate protocol context and results around the shared audited tool dispatcher."""

from collections.abc import Sequence
from functools import partial

from anyio import to_thread
from fastmcp import Context
from fastmcp.tools import ToolResult

from datakeel.core.agent_models import ToolDefinition
from datakeel.core.errors import AuthorizationError
from datakeel.core.models import JsonDocument
from datakeel.mcp.local_tools import LOCAL_TOOL_NAMES, invoke_local_tool
from datakeel.mcp.options import GatewayOptions
from datakeel.mcp.scope import rejected_call, scoped_arguments
from datakeel.mcp.scoped_datasets import invoke_scoped_datasets
from datakeel.ontology.tool_models import ToolCallContext, ToolOutcome
from datakeel.ontology.tooling import invoke_tool
from datakeel.storage.database import Database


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
    policy = options or GatewayOptions()
    caller = caller_context(context)
    try:
        arguments = scoped_arguments(name, arguments, catalog, policy)
    except AuthorizationError as error:
        outcome = await to_thread.run_sync(
            partial(rejected_call, db, name, arguments, caller, str(error))
        )
        return _result(outcome)
    if policy.dataset_id is not None and name == "list_datasets":
        outcome = await to_thread.run_sync(partial(invoke_scoped_datasets, db, arguments, caller))
    elif name in LOCAL_TOOL_NAMES:
        outcome = await to_thread.run_sync(
            partial(invoke_local_tool, db, name, arguments, caller_context(context), catalog)
        )
    else:
        outcome = await to_thread.run_sync(
            partial(invoke_tool, db, name, arguments, caller_context(context), entry="mcp")
        )
    return _result(outcome)


def _result(outcome: ToolOutcome) -> ToolResult:
    return ToolResult(
        content=outcome.model_dump_json(),
        structured_content=outcome.model_dump(mode="json"),
        is_error=outcome.status == "FAILED",
    )
