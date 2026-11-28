# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Offline bearer verification and RFC 9728 discovery for evidence requests."""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Annotated

from anyio import to_thread
from fastmcp.server.auth import AccessToken, RemoteAuthProvider, TokenVerifier
from fastmcp.server.dependencies import get_access_token
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import GuestProtocol, RSAKey
from pydantic import AnyHttpUrl, ConfigDict, Field

from datakeel.core.errors import AuthorizationError, NotFoundError
from datakeel.core.models import BoundaryModel, utcnow
from datakeel.storage.identity_store import user_in_session

if TYPE_CHECKING:
    from datakeel.mcp.protected_config import ProtectedEvidenceConfig
    from datakeel.storage.database import Database

_NumericDate = Annotated[float, Field(strict=True, allow_inf_nan=False)]
_COMPACT_JWS = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


class _Claims(BoundaryModel):
    # An external AS may include additional claims. Discard them at the verification boundary.
    model_config = ConfigDict(extra="ignore", frozen=True, hide_input_in_errors=True)
    iss: str
    sub: str
    aud: str | list[str]
    exp: _NumericDate
    nbf: _NumericDate = 0
    scope: str = ""


class _MappedToken(AccessToken):
    """Only this credential-free projection may enter the protected MCP dispatch path."""


class EvidenceTokenVerifier(TokenVerifier):
    """Verify with the locked JOSE implementation through FastMCP's token verifier API."""

    def __init__(self, db: Database, config: ProtectedEvidenceConfig) -> None:
        """Prepare keys once while leaving identity and grant checks live."""
        super().__init__(required_scopes=list(config.required_scopes))
        self._db = db
        self._config = config
        self._keys = {key.kid: RSAKey.import_key(key.public_key) for key in config.public_keys}
        self._operators = {(item.issuer, item.subject): item.operator for item in config.subjects}

    def _key(self, envelope: GuestProtocol) -> RSAKey:
        header = envelope.headers()
        kid: object = header.get("kid")
        if not isinstance(kid, str) or header.keys() - {"alg", "kid", "typ"}:
            msg = "Expected an inline key identifier"
            raise ValueError(msg)
        return self._keys[kid]

    async def verify_token(self, token: str) -> AccessToken | None:
        """Validate every request and project only mapped authority into the SDK context."""
        if len(token) > self._config.max_token_bytes or not _COMPACT_JWS.fullmatch(token):
            return None
        try:
            verified = jwt.decode(token, self._key, algorithms=[self._config.algorithm])
            claims = _Claims.model_validate(verified.claims)
        except (
            JoseError,
            ValueError,
            LookupError,
            TypeError,
            AttributeError,
            OverflowError,
            RecursionError,
        ):
            # Neither JOSE errors nor validation errors are safe to render or log.
            return None
        now = utcnow().timestamp()
        if not claims.nbf <= now < claims.exp:
            return None
        if claims.aud not in (self._config.audience, [self._config.audience]):
            return None
        operator = self._operators.get((claims.iss, claims.sub))
        if operator is None or not await to_thread.run_sync(self._active, operator):
            return None
        scopes = set(claims.scope.split(" "))
        return _MappedToken(
            token="",
            client_id=operator,
            subject=operator,
            scopes=[scope for scope in self.required_scopes if scope in scopes],
            expires_at=int(claims.exp),
            resource=self._config.audience,
        )

    def _active(self, operator: str) -> bool:
        with self._db.session() as session:
            try:
                return user_in_session(session, operator).status == "active"
            except NotFoundError:
                return False


def _safe_handler_log(record: logging.LogRecord) -> bool:
    # The pinned SDK debug-logs raw names, URIs and arguments before its MCP middleware.
    # Omit those records only for this provider, including when local servers share a process.
    return not (
        record.levelno == logging.DEBUG
        and record.args
        and isinstance(get_access_token(), _MappedToken)
    )


def create_auth_provider(db: Database, config: ProtectedEvidenceConfig) -> RemoteAuthProvider:
    """Delegate RFC 9728 metadata and 401/403 enforcement to the pinned SDK."""
    logging.getLogger("fastmcp.server.mixins.mcp_operations").addFilter(_safe_handler_log)
    return RemoteAuthProvider(
        token_verifier=EvidenceTokenVerifier(db, config),
        authorization_servers=[AnyHttpUrl(config.authorization_server)],
        base_url=config.audience.removesuffix(config.resource_path),
        resource_name="Datakeel evidence",
    )


def protected_actor() -> str:
    """Retrieve the current request's verified operator or refuse protected dispatch."""
    token = get_access_token()
    if not isinstance(token, _MappedToken):
        msg = "An authenticated evidence operator is required"
        raise AuthorizationError(msg)
    return token.client_id
