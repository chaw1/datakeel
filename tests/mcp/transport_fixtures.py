# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Open maintained FastMCP client sessions across the public CLI or a loopback listener."""

from __future__ import annotations

import asyncio
import socket
import sys
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Literal

import httpx2
import uvicorn
from fastmcp import Client
from fastmcp.client.transports import (
    ClientTransport,
    SSETransport,
    StdioTransport,
    StreamableHttpTransport,
)
from mcp_types import Implementation

from datakeel.mcp import create_server

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator
    from pathlib import Path

    from datakeel.mcp.options import GatewayOptions
    from datakeel.storage.database import Database

type ProtocolClient = Client[ClientTransport]
HttpMode = Literal["sse", "streamable-http"]


def stdio_client(tmp_path: Path, database_url: str, *gateway_args: str) -> ProtocolClient:
    """Start the public CLI against the caller's private SQLite fixture."""
    environment = {
        "DATAKEEL_DATABASE_URL": database_url,
        "DATAKEEL_HOME": str(tmp_path / "home"),
        **dict.fromkeys(("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"), ""),
        **dict.fromkeys(("http_proxy", "https_proxy", "all_proxy"), ""),
    }
    transport = StdioTransport(
        command=sys.executable,
        args=["-m", "datakeel.cli", "mcp", *gateway_args],
        env=environment,
        keep_alive=False,
        log_file=tmp_path / "stdio.log",
    )

    return Client[ClientTransport](
        transport,
        mode="legacy",
        client_info=Implementation(name="protocol-fixture", version="1"),
    )


def _local_http_client(
    headers: dict[str, str] | None = None,
    timeout: httpx2.Timeout | None = None,
    auth: httpx2.Auth | None = None,
    *,
    follow_redirects: bool = False,
) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(
        headers=headers,
        timeout=timeout,
        auth=auth,
        follow_redirects=follow_redirects,
        trust_env=False,
    )


class ReadyServer(uvicorn.Server):
    """Signal completed socket startup without timing assumptions or polling."""

    def __init__(self, config: uvicorn.Config) -> None:
        """Attach a readiness event to the local test server."""
        super().__init__(config)
        self.ready = asyncio.Event()

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        """Notify the client only after the prebound listener is accepting requests."""
        await super().startup(sockets)
        self.ready.set()


@asynccontextmanager
async def loopback_client(
    db: Database, transport_name: HttpMode, options: GatewayOptions | None = None
) -> AsyncGenerator[ProtocolClient]:
    """Serve a scoped gateway on an ephemeral loopback port and close it after the session."""
    path = "/sse" if transport_name == "sse" else "/mcp"
    app = create_server(db, options).http_app(transport=transport_name, path=path)
    server = ReadyServer(uvicorn.Config(app, log_level="warning", timeout_graceful_shutdown=2))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            await asyncio.wait_for(server.ready.wait(), timeout=5)
            transport_type = SSETransport if transport_name == "sse" else StreamableHttpTransport
            transport = transport_type(
                f"http://127.0.0.1:{listener.getsockname()[1]}{path}",
                httpx_client_factory=_local_http_client,
            )
            async with Client[ClientTransport](
                transport,
                mode="legacy",
                client_info=Implementation(name="protocol-fixture", version="1"),
            ) as client:
                yield client
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, timeout=5)
