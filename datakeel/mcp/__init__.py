# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Controlled MCP gateway over stdio, legacy SSE and Streamable HTTP."""

from datakeel.mcp.protected_server import create_protected_server
from datakeel.mcp.server import create_server

__all__ = ["create_protected_server", "create_server"]
