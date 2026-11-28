# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Record authenticated evidence requests without storing their wire payloads."""

from __future__ import annotations

from time import perf_counter
from typing import TYPE_CHECKING

from anyio import to_thread
from fastmcp.exceptions import DisabledError, NotFoundError, PromptError, ResourceError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools import ToolResult
from mcp_types import CallToolRequestParams, ReadResourceRequestParams

from datakeel.actions.policy import digest
from datakeel.mcp.evidence_uri import is_evidence_uri
from datakeel.mcp.protected_auth import protected_actor
from datakeel.ontology.tool_models import ToolCallContext, ToolInvocationStart, ToolOutcome
from datakeel.storage.tool_invocations import begin_invocation, finish_invocation

if TYPE_CHECKING:
    from datakeel.storage.database import Database


_AUDITED = frozenset(
    {
        "tools/list",
        "tools/call",
        "resources/list",
        "resources/templates/list",
        "resources/read",
        "prompts/list",
        "prompts/get",
    }
)


def _invocation(method: str, message: object) -> ToolInvocationStart:
    name = method
    parameters: object = {}
    if isinstance(message, CallToolRequestParams):
        if message.name == "find_evidence_refs":
            name = message.name
        parameters = {"tool": message.name, "arguments": message.arguments}
    elif isinstance(message, ReadResourceRequestParams):
        parameters = {"uri": str(message.uri)}
    return ToolInvocationStart(
        name=name,
        arguments_digest=digest(parameters),
        argument_keys=[],
        context=ToolCallContext(actor=protected_actor(), agent_id="mcp"),
        asset_refs=[],
    )


class EvidenceAudit(Middleware):
    """Attribute discovery, reads and rejected direct invocations to the verified operator."""

    def __init__(self, db: Database) -> None:
        """Bind the local audit log to this gateway instance."""
        self._db = db

    async def on_request[T, R](self, context: MiddlewareContext[T], call_next: CallNext[T, R]) -> R:
        """Finish a content-free audit before returning the result to the caller."""
        method = context.method
        if method not in _AUDITED:
            return await call_next(context)
        started = perf_counter()
        invocation = _invocation(method, context.message)
        identifier = await to_thread.run_sync(begin_invocation, self._db, invocation)
        succeeded = False
        try:
            if method == "prompts/get":
                msg = "Prompt unavailable"
                raise PromptError(msg)
            if isinstance(context.message, ReadResourceRequestParams) and not is_evidence_uri(
                str(context.message.uri)
            ):
                msg = "Evidence resource unavailable"
                raise ResourceError(msg)
            result = await call_next(context)
        except (DisabledError, NotFoundError):
            if method != "resources/read":
                raise
            # SDK resource lookup errors otherwise reproduce the requested URI in error.data.
            msg = "Evidence resource unavailable"
            raise ResourceError(msg) from None
        else:
            succeeded = not (isinstance(result, ToolResult) and result.is_error)
            return result
        finally:
            outcome = ToolOutcome(
                name=invocation.name,
                status="SUCCEEDED" if succeeded else "FAILED",
                error=None if succeeded else "Evidence request denied or unavailable",
                invocation_id=identifier,
            )
            await to_thread.run_sync(
                finish_invocation, self._db, outcome, (perf_counter() - started) * 1000
            )

    async def on_call_tool(
        self,
        context: MiddlewareContext[CallToolRequestParams],
        call_next: CallNext[CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        """Reject unknown tools before lookup, execution or reflection of their names."""
        if context.message.name != "find_evidence_refs":
            return ToolResult(content="Tool unavailable", is_error=True)
        return await call_next(context)
