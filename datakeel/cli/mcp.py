# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Run the local governed gateway over stdio, legacy SSE or Streamable HTTP."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from datakeel.cli.parsers import CommandGroup
    from datakeel.mcp.options import Profile
    from datakeel.storage.database import Database


def register(commands: CommandGroup) -> None:
    """Register gateway options without expanding the root command parser."""
    command = commands.add_parser("mcp")
    command.add_argument(
        "--transport", choices=["stdio", "sse", "streamable-http"], default="stdio"
    )
    command.add_argument(
        "--profile",
        choices=["readonly", "delivery", "governance", "production", "all"],
        default="all",
    )
    command.add_argument("--dataset", dest="dataset_id")
    command.add_argument("--host", default="127.0.0.1")
    command.add_argument("--port", type=int, default=8766)


def serve(
    db: Database,
    transport: Literal["stdio", "sse", "streamable-http"],
    host: str,
    port: int,
    profile: Profile = "all",
    dataset_id: str | None = None,
) -> None:
    """Keep stdout protocol-only and release the database when the transport exits."""
    # Server dependencies are unnecessary for offline demo and evaluation commands.
    from datakeel.mcp import create_server  # noqa: PLC0415
    from datakeel.mcp.options import GatewayOptions  # noqa: PLC0415

    try:
        server = create_server(db, GatewayOptions(profile=profile, dataset_id=dataset_id))
        if transport == "stdio":
            server.run(transport="stdio", show_banner=False)
        else:
            server.run(
                transport=transport,
                host=host,
                port=port,
                path="/sse" if transport == "sse" else "/mcp",
                show_banner=False,
            )
    finally:
        db.engine.dispose()
