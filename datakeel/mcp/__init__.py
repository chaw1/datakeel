# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Controlled MCP gateway over stdio, legacy SSE and Streamable HTTP."""

from datakeel.mcp.server import create_server

__all__ = ["create_server"]
