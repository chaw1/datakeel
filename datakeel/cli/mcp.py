# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Launch the local gateway or the configured protected evidence endpoint."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from datakeel.cli.parsers import CommandGroup
    from datakeel.mcp.options import Profile
    from datakeel.storage.database import Database

_PROTECTED_CONFIG = "DATAKEEL_MCP_PROTECTED_CONFIG"


def register(commands: CommandGroup) -> None:
    """Register gateway options without expanding the root command parser."""
    command = commands.add_parser("mcp")
    command.add_argument(
        "--transport", choices=["stdio", "sse", "streamable-http"], default="stdio"
    )
    command.add_argument(
        "--profile",
        choices=["readonly", "delivery", "governance", "production", "all", "protected-evidence"],
        default="protected-evidence" if _PROTECTED_CONFIG in os.environ else "all",
        help=f"Gateway catalog. Set {_PROTECTED_CONFIG} to a local JSON file for protected HTTP.",
    )
    command.add_argument("--dataset", dest="dataset_id")
    command.add_argument("--host", default="127.0.0.1")
    command.add_argument("--port", type=int, default=8766)


def serve(
    db: Database,
    transport: Literal["stdio", "sse", "streamable-http"],
    host: str,
    port: int,
    profile: Profile | Literal["protected-evidence"] = "all",
    dataset_id: str | None = None,
) -> None:
    """Keep stdout protocol-only and release the database when the transport exits."""
    # Server dependencies are unnecessary for offline demo and evaluation commands.
    from datakeel.mcp import create_server  # noqa: PLC0415
    from datakeel.mcp.options import GatewayOptions  # noqa: PLC0415

    try:
        config_path = os.environ.get(_PROTECTED_CONFIG)
        if profile == "protected-evidence":
            if transport != "streamable-http" or not config_path:
                msg = f"protected-evidence requires Streamable HTTP and {_PROTECTED_CONFIG}"
                raise ValueError(msg)
            _serve_protected(db, config_path, host, port, dataset_id)
            return
        if config_path is not None:
            msg = f"{_PROTECTED_CONFIG} cannot be combined with a local gateway profile"
            raise ValueError(msg)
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


def _serve_protected(
    db: Database, config_path: str, host: str, port: int, dataset_id: str | None
) -> None:
    from pydantic import ValidationError  # noqa: PLC0415

    from datakeel.mcp import create_protected_server  # noqa: PLC0415
    from datakeel.mcp.protected_config import ProtectedEvidenceConfig  # noqa: PLC0415

    try:
        config = ProtectedEvidenceConfig.model_validate_json(Path(config_path).read_bytes())
    except (OSError, ValidationError):
        # Configuration errors can contain pasted credentials or whole input documents.
        msg = f"Cannot read a valid protected evidence JSON file from {_PROTECTED_CONFIG}"
        raise ValueError(msg) from None
    server = create_protected_server(db, config, dataset_id)
    server.run(host=host, port=port)
