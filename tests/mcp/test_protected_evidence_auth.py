# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise the protected HTTP boundary with offline keys and a real operator registry."""

from __future__ import annotations

import logging
from base64 import urlsafe_b64decode
from typing import TYPE_CHECKING

from joserfc import jwt
from joserfc.jwk import RSAKey
from starlette.testclient import TestClient

from datakeel.core.identity_models import User
from datakeel.core.models import utcnow
from datakeel.mcp import create_protected_server
from datakeel.mcp.protected_config import ProtectedEvidenceConfig
from datakeel.storage.identity_rows import UserRow

if TYPE_CHECKING:
    import pytest
    from httpx2 import Response
    from pydantic import JsonValue

    from datakeel.storage.database import Database

PRIVATE_NOTE = "fixture-claims-canary-86"
ISSUER = "https://identity.example/issuer"
AS_URL = "https://identity.example/authorize-tenant"
AUDIENCE = "https://gateway.example/custom/mcp"


def set_operator(db: Database, operator: str, *, enabled: bool) -> None:
    """Set the live local registration in the isolated SQL fixture."""
    user = User(id=operator, display_name=operator, status="active" if enabled else "disabled")
    with db.session() as session:
        session.merge(UserRow(id=user.id, payload=user.model_dump(mode="json")))
        session.commit()


class IssuerFixture:
    """Generate two rotating signing keys and map distinct subjects to registered operators."""

    def __init__(self, db: Database, audience: str = AUDIENCE) -> None:
        """Hold signing material in memory and give the server only public keys."""
        self.keys = {kid: RSAKey.generate_key() for kid in ("key1", "key2")}
        self.config = ProtectedEvidenceConfig.model_validate(
            {
                "issuer": ISSUER,
                "authorization_server": AS_URL,
                "audience": audience,
                "algorithm": "RS256",
                "required_scopes": ["evidence:read"],
                "public_keys": [
                    {"kid": kid, "pem": key.as_pem().decode()} for kid, key in self.keys.items()
                ],
                "subjects": [
                    {"issuer": ISSUER, "subject": "subject-" + tag, "operator": "operator-" + tag}
                    for tag in ("a", "b")
                ],
            }
        )
        for actor in ("operator-a", "operator-b"):
            set_operator(db, actor, enabled=True)

    def token(
        self,
        subject: str = "subject-a",
        *,
        kid: str = "key1",
        claims: dict[str, JsonValue] | None = None,
        omit: tuple[str, ...] = (),
    ) -> str:
        """Sign the selected claims and key ID, including intentionally invalid fixtures."""
        payload: dict[str, JsonValue] = {
            "iss": ISSUER,
            "sub": subject,
            "aud": self.config.audience,
            "exp": int(utcnow().timestamp()) + 3600,
            "scope": "evidence:read",
            "private_note": PRIVATE_NOTE,
            **(claims or {}),
        }
        for name in omit:
            del payload[name]
        return jwt.encode(
            {"alg": "RS256", "kid": kid}, payload, self.keys.get(kid, self.keys["key1"])
        )


def _post(wire: TestClient, token: str | None) -> Response:
    headers = {
        "Accept": "application/json, text/event-stream",
        "X-Forwarded-Host": "untrusted.example",
        "X-Datakeel-Actor": "local",
    }
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    return wire.post(
        "/custom/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "local", "version": "1"},
            },
        },
    )


def _invalid_tokens(issuer: IssuerFixture) -> dict[str, str | None]:
    valid = issuer.token()
    header, payload, signature = valid.split(".")
    swapped = "A" if signature[0] != "A" else "B"
    key = issuer.keys["key1"]
    claims = jwt.decode(valid, key).claims
    return {
        "missing": None,
        "expired": issuer.token(claims={"exp": 1}),
        "missing exp": issuer.token(omit=("exp",)),
        "invalid exp": issuer.token(claims={"exp": True}),
        "untrusted time": issuer.token(claims={"nbf": int(utcnow().timestamp()) + 1800}),
        "wrong issuer": issuer.token(claims={"iss": "https://identity.example/other"}),
        "wrong path": issuer.token(claims={"aud": "https://gateway.example/mcp"}),
        "evidence URI": issuer.token(claims={"aud": "datakeel://datasets"}),
        "multiple audiences": issuer.token(claims={"aud": [AUDIENCE, AS_URL]}),
        "forwarded host": issuer.token(claims={"aud": "https://untrusted.example/custom/mcp"}),
        "unknown key": issuer.token(kid="unregistered"),
        "another algorithm": jwt.encode({"alg": "RS512", "kid": "key1"}, claims, key, ["RS512"]),
        "missing key ID": jwt.encode({"alg": "RS256"}, claims, key),
        "untrusted key URL": jwt.encode(
            {"alg": "RS256", "kid": "key1", "jku": "https://other.example/keys"}, claims, key
        ),
        "different signature": ".".join((header, payload, swapped + signature[1:])),
        "unknown subject": issuer.token(subject="local"),
        "missing subject": issuer.token(omit=("sub",)),
        "non-JWT": PRIVATE_NOTE,
        "oversized": issuer.token(claims={"padding": "x" * 16384}),
    }


def test_invalid_tokens_advertise_the_fixed_metadata_url_and_keep_diagnostics_private(
    db: Database, caplog: pytest.LogCaptureFixture, offline_network: None
) -> None:
    """Every denial supplies the canonical discovery challenge before protocol dispatch."""
    issuer = IssuerFixture(db)
    server = create_protected_server(db, issuer.config)
    metadata_path = "/.well-known/oauth-protected-resource/custom/mcp"
    caplog.set_level(logging.DEBUG)
    with TestClient(server.http_app(), base_url="https://gateway.example") as wire:
        for reason, token in _invalid_tokens(issuer).items():
            response = _post(wire, token)
            assert response.status_code == 401, reason
            challenge = response.headers["WWW-Authenticate"]
            assert f'resource_metadata="https://gateway.example{metadata_path}"' in challenge
            diagnostics = caplog.text + response.text + challenge
            assert PRIVATE_NOTE not in diagnostics
            assert token is None or token not in diagnostics
        metadata = wire.get(metadata_path, headers={"X-Forwarded-Host": "untrusted.example"})
        assert metadata.status_code == 200
        assert metadata.json()["resource"] == AUDIENCE
        assert metadata.json()["authorization_servers"] == [AS_URL]
        assert metadata.json()["scopes_supported"] == ["evidence:read"]
        assert wire.delete("/custom/mcp").status_code == 401
        assert wire.get("/custom/mcp").status_code == 405
        assert wire.get("/sse").status_code == 404


def test_request_host_cannot_supply_audience_or_metadata_authority(
    db: Database, offline_network: None
) -> None:
    """A loopback proxy can forward HTTP while the token remains bound to its public HTTPS URI."""
    issuer = IssuerFixture(db)
    server = create_protected_server(db, issuer.config)
    with TestClient(server.http_app(), base_url="http://127.0.0.1") as wire:
        denied = _post(wire, issuer.token(claims={"aud": "http://127.0.0.1/custom/mcp"}))
        assert denied.status_code == 401
        assert "https://gateway.example/.well-known/" in denied.headers["WWW-Authenticate"]
        assert _post(wire, issuer.token()).status_code == 200


def test_rotating_keys_grant_access_and_scope_denials_are_forbidden(
    db: Database, offline_network: None
) -> None:
    """Both trusted keys work, and a valid identity with missing permission gets 403."""
    issuer = IssuerFixture(db)
    server = create_protected_server(db, issuer.config)
    with TestClient(server.http_app(), base_url="https://gateway.example") as wire:
        for kid in issuer.keys:
            response = _post(wire, issuer.token(kid=kid))
            assert response.status_code == 200
            assert response.json()["result"]["protocolVersion"] == "2025-11-25"
        for token in (issuer.token(omit=("scope",)), issuer.token(claims={"scope": "other"})):
            response = _post(wire, token)
            assert response.status_code == 403
            assert 'error="insufficient_scope"' in response.headers["WWW-Authenticate"]
        token = issuer.token()
        set_operator(db, "operator-a", enabled=False)
        assert _post(wire, token).status_code == 401


def test_size_limit_includes_all_bytes_and_permits_the_configured_maximum(
    db: Database, offline_network: None
) -> None:
    """The same correctly signed token is accepted at its exact length and refused one byte over."""
    issuer = IssuerFixture(db)
    token = issuer.token()
    for limit, status in ((len(token), 200), (len(token) - 1, 401)):
        config = ProtectedEvidenceConfig.model_validate(
            {**issuer.config.model_dump(), "max_token_bytes": limit}
        )
        server = create_protected_server(db, config)
        with TestClient(server.http_app(), base_url="https://gateway.example") as wire:
            assert _post(wire, token).status_code == status


def test_retired_key_is_rejected_while_the_remaining_key_works(
    db: Database, offline_network: None
) -> None:
    """Rebuild a gateway at the end of a rotation with just the new public key."""
    issuer = IssuerFixture(db)
    rotated = ProtectedEvidenceConfig.model_validate(
        {**issuer.config.model_dump(), "public_keys": [issuer.config.public_keys[1]]}
    )
    server = create_protected_server(db, rotated)
    with TestClient(server.http_app(), base_url="https://gateway.example") as wire:
        assert _post(wire, issuer.token(kid="key1")).status_code == 401
        assert _post(wire, issuer.token(kid="key2")).status_code == 200


def test_default_ceiling_accepts_16_kib_and_rejects_one_extra_byte(
    db: Database, offline_network: None
) -> None:
    """Pad a signed JWT payload to exercise both sides of the production verifier's limit."""
    issuer = IssuerFixture(db)
    header, body, signature = issuer.token(claims={"padding": ""}).split(".")
    body_length = len(urlsafe_b64decode(body + "=="))
    server = create_protected_server(db, issuer.config)
    with TestClient(server.http_app(), base_url="https://gateway.example") as wire:
        for size, expected in ((16384, 200), (16385, 401)):
            encoded_body = size - len(header) - len(signature) - 2
            padding = 3 * encoded_body // 4 - body_length
            claims: dict[str, JsonValue] = {"padding": "x" * padding}
            token = issuer.token(claims=claims)
            assert len(token.encode("ascii")) == size
            assert _post(wire, token).status_code == expected
