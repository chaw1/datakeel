# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Serve a stateless MCP evidence catalog under deployment-defined bearer authentication."""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import uvicorn
from anyio import to_thread
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.http import StarletteWithLifespan, create_streamable_http_app
from pydantic import JsonValue, ValidationError

from datakeel.core.errors import DatakeelError
from datakeel.core.models import JsonDocument
from datakeel.mcp.evidence_refs import evidence_ref_error, evidence_ref_result, find_evidence_refs
from datakeel.mcp.evidence_resource import register_evidence_resource
from datakeel.mcp.local_tools import local_tool_definitions
from datakeel.mcp.options import GatewayOptions
from datakeel.mcp.protected_audit import EvidenceAudit
from datakeel.mcp.protected_auth import create_auth_provider, protected_actor
from datakeel.mcp.protected_config import MAX_TOKEN_BYTES
from datakeel.mcp.scope import scoped_arguments
from datakeel.mcp.server import ControlledTool
from datakeel.ontology.tool_models import ToolCallContext
from datakeel.versioning import require_current

if TYPE_CHECKING:
    from fastmcp.tools import ToolResult

    from datakeel.mcp.protected_config import ProtectedEvidenceConfig
    from datakeel.storage.database import Database


# h11 buffers the entire fragmented request head, including the JWT and other MCP headers.
_MAX_HTTP_HEAD_BYTES = 2 * MAX_TOKEN_BYTES


class _EvidenceTool(ControlledTool):
    async def run(self, arguments: dict[str, JsonValue]) -> ToolResult:
        """Bind the current operator before handing the authorized query to a worker."""
        caller = ToolCallContext(actor=protected_actor(), agent_id="mcp")
        try:
            bound = scoped_arguments(
                self.name, JsonDocument.model_validate(arguments), self._catalog, self._options
            )
            outcome = await to_thread.run_sync(
                find_evidence_refs, self._database, bound, caller, self._options
            )
            return evidence_ref_result(outcome)
        except (DatakeelError, ValidationError):
            return evidence_ref_error()
        except Exception:  # noqa: BLE001  # Storage exceptions may include bound values.
            msg = "Evidence discovery unavailable"
            raise ToolError(msg) from None


class ProtectedEvidenceGateway:
    """Expose only the authenticated Streamable HTTP app, with no legacy transport switch."""

    def __init__(self, app: StarletteWithLifespan) -> None:
        """Keep the transport and catalog fixed for the lifetime of this gateway."""
        self._app = app

    def http_app(self) -> StarletteWithLifespan:
        """Return the ASGI application including its required lifespan."""
        return self._app

    def run(self, *, host: str, port: int) -> None:
        """Listen on the selected interface and keep request URLs out of access logs."""
        uvicorn.run(
            self._app,
            host=host,
            port=port,
            access_log=False,
            h11_max_incomplete_event_size=_MAX_HTTP_HEAD_BYTES,
        )


def create_protected_server(
    db: Database, config: ProtectedEvidenceConfig, dataset_id: str | None = None
) -> ProtectedEvidenceGateway:
    """Build the isolated evidence catalog and pin authentication to the canonical endpoint."""
    if db.sqlite:
        require_current(db)
    auth = create_auth_provider(db, config)
    server: FastMCP = FastMCP(
        "Datakeel Evidence",
        instructions="Discover evidence with find_evidence_refs and read its version-pinned URI.",
        auth=auth,
        middleware=[EvidenceAudit(db)],
        strict_input_validation=False,
        mask_error_details=True,
        tasks=False,
    )
    options = GatewayOptions(profile="readonly", dataset_id=dataset_id)
    definition = next(d for d in local_tool_definitions(options) if d.name == "find_evidence_refs")
    server.add_tool(_EvidenceTool.create(db, definition, (definition,), options))
    register_evidence_resource(server, db, options, external_actor=protected_actor)
    return ProtectedEvidenceGateway(
        create_streamable_http_app(
            server,
            config.resource_path,
            auth=auth,
            stateless_http=True,
            json_response=True,
            host_origin_protection=True,
            allowed_hosts=[urlsplit(config.audience).netloc],
        )
    )
