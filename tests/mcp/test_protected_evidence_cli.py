# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Prove explicit deployment configuration reaches the CLI and incompatible modes fail closed."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Literal
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from datakeel import cli
from datakeel.cli.mcp import serve
from datakeel.mcp.protected_config import ProtectedEvidenceConfig
from tests.mcp.test_protected_evidence_auth import ISSUER, PRIVATE_NOTE, IssuerFixture

if TYPE_CHECKING:
    from pathlib import Path

    from datakeel.storage.database import Database

CONFIG_ENV = "DATAKEEL_MCP_PROTECTED_CONFIG"


def test_cli_config_uses_protected_factory_and_keeps_configured_resource_path(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Resolve the normal parser default from the explicit file and dispatch its exact policy."""
    issuer = IssuerFixture(db)
    document = issuer.config.model_dump(mode="json")
    document["public_keys"] = [
        {"kid": kid, "pem": key.as_pem().decode()} for kid, key in issuer.keys.items()
    ]
    config_path = tmp_path / "evidence.json"
    config_path.write_text(json.dumps(document))
    monkeypatch.setenv(CONFIG_ENV, str(config_path))
    run = MagicMock()
    monkeypatch.setattr("datakeel.mcp.create_protected_server", run)
    args = cli.parser().parse_args(["mcp", "--transport", "streamable-http", "--dataset", "set"])
    serve(db, args.transport, args.host, args.port, args.profile, args.dataset_id)
    run.assert_called_once_with(db, issuer.config, "set")
    run.return_value.run.assert_called_once_with(host="127.0.0.1", port=8766)


@pytest.mark.parametrize("transport", ["stdio", "sse"])
def test_protected_profile_rejects_legacy_transports_before_listening(
    db: Database, monkeypatch: pytest.MonkeyPatch, transport: Literal["stdio", "sse"]
) -> None:
    """Explicitly configuring trust cannot leave unprotected pipes or a legacy listener."""
    monkeypatch.setenv(CONFIG_ENV, "unused.json")
    with pytest.raises(ValueError, match="Streamable HTTP"):
        serve(db, transport, "127.0.0.1", 8766, "protected-evidence")


def test_protected_configuration_rejects_legacy_catalogs_even_on_http(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An explicit full or readonly profile never widens a configured gateway."""
    monkeypatch.setenv(CONFIG_ENV, "unused.json")
    for arg in ("all", "readonly", "delivery", "governance", "production"):
        args = cli.parser().parse_args(["mcp", "--transport", "streamable-http", "--profile", arg])
        with pytest.raises(ValueError, match="local gateway profile"):
            serve(db, args.transport, args.host, args.port, args.profile)


def test_missing_or_invalid_file_never_falls_back_or_prints_its_contents(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bad trust files fail startup without exposing accidentally pasted secrets."""
    monkeypatch.delenv(CONFIG_ENV, raising=False)
    with pytest.raises(ValueError, match=CONFIG_ENV):
        serve(db, "streamable-http", "127.0.0.1", 8766, "protected-evidence")
    path = tmp_path / "absent.json"
    monkeypatch.setenv(CONFIG_ENV, str(path))
    for invalid in (None, PRIVATE_NOTE, json.dumps({"unexpected": PRIVATE_NOTE})):
        if invalid:
            path.write_text(invalid)
        with pytest.raises(ValueError, match="protected evidence JSON") as caught:
            serve(db, "streamable-http", "127.0.0.1", 8766, "protected-evidence")
        assert PRIVATE_NOTE not in str(caught.value)


def test_invalid_trust_or_mapping_is_rejected_at_startup(db: Database) -> None:
    """Reject unusable or ambiguous deployments before accepting protocol messages."""
    issuer = IssuerFixture(db)
    data = issuer.config.model_dump()
    mapping = {"issuer": ISSUER, "subject": "subject-a", "operator": "local"}
    invalid_changes: tuple[dict[str, object], ...] = (
        {"algorithm": "HS256"},
        {"max_token_bytes": 16385},
        {"max_token_bytes": 0},
        {"audience": "https://gateway.example"},
        {"audience": "https://gateway.example/mcp?resource=abc"},
        {"authorization_server": "http://untrusted.example/authorize"},
        {"required_scopes": []},
        {"subjects": [mapping]},
        {"subjects": [data["subjects"][0], data["subjects"][0]]},
        {"subjects": [{**mapping, "issuer": "https://other.example", "operator": "a"}]},
        {"public_keys": []},
        {"public_keys": [{"kid": "broken", "pem": PRIVATE_NOTE}]},
        {"public_keys": [{"kid": "private", "pem": issuer.keys["key1"].as_pem(private=True)}]},
        {"public_keys": [data["public_keys"][0], data["public_keys"][0]]},
    )
    for change in invalid_changes:
        with pytest.raises(ValidationError):
            ProtectedEvidenceConfig.model_validate({**data, **change})
