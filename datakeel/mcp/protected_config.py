# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Deployment-owned trust policy for an external evidence resource server."""

import re
from functools import cached_property
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from pydantic import AnyHttpUrl, ConfigDict, Field, SecretStr, field_validator, model_validator

from datakeel.core.models import BoundaryModel

MAX_TOKEN_BYTES = 16 * 1024
_MIN_RSA_BITS = 2048
_PUBLIC_PEM = re.compile(
    r"-----BEGIN ((?:RSA )?PUBLIC KEY)-----[\r\n]+[A-Za-z0-9+/=\r\n]+-----END \1-----"
)
_Identifier = Annotated[str, Field(min_length=1, max_length=256, pattern=r"^[^\s\x00-\x1f\x7f]+$")]
_Scope = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[\x21\x23-\x5B\x5D-\x7E]+$")]


class TrustedPublicKey(BoundaryModel):
    """Bind a JWT key identifier to a local public RSA verification key."""

    model_config = ConfigDict(hide_input_in_errors=True)

    kid: _Identifier
    pem: SecretStr

    @cached_property
    def public_key(self) -> RSAPublicKey:
        """Parse only public PEM material appropriate for RS256."""
        source = self.pem.get_secret_value().strip()
        if not _PUBLIC_PEM.fullmatch(source):
            msg = "Expected a single public PEM key"
            raise ValueError(msg)
        try:
            key = load_pem_public_key(source.encode("ascii"))
        except (UnsupportedAlgorithm, ValueError):
            msg = "Invalid public PEM key"
            raise ValueError(msg) from None
        if isinstance(key, RSAPublicKey):
            return key
        msg = "RS256 requires a public RSA key"
        raise ValueError(msg)

    @model_validator(mode="after")
    def validate_key(self) -> Self:
        """Validate every key when loading the policy, including rotation keys."""
        if self.public_key.key_size < _MIN_RSA_BITS:
            msg = "RS256 requires a public RSA key of at least 2048 bits"
            raise ValueError(msg)
        return self


class SubjectBinding(BoundaryModel):
    """Bind an exact issuer/subject pair to a registered local identity."""

    issuer: str
    subject: _Identifier
    operator: _Identifier

    @field_validator("operator")
    @classmethod
    def external_operator(cls, value: str) -> str:
        """Reserve the built-in operator identities for local transports."""
        if value in {"local", "local-user"}:
            msg = "Built-in local identities cannot be bound to external subjects"
            raise ValueError(msg)
        return value


class ProtectedEvidenceConfig(BoundaryModel):
    """Define the resource URI, static key ring and accepted external identities."""

    model_config = ConfigDict(hide_input_in_errors=True)

    issuer: str
    audience: str
    authorization_server: str
    algorithm: Literal["RS256"]
    required_scopes: tuple[_Scope, ...] = Field(min_length=1)
    public_keys: tuple[TrustedPublicKey, ...] = Field(min_length=1)
    subjects: tuple[SubjectBinding, ...] = Field(min_length=1)
    max_token_bytes: int = Field(default=MAX_TOKEN_BYTES, ge=1, le=MAX_TOKEN_BYTES, strict=True)

    @field_validator("audience", "authorization_server", "issuer")
    @classmethod
    def server_uri(cls, value: str) -> str:
        """Keep exact issuer spelling while enforcing safe HTTP resource identifiers."""
        url = AnyHttpUrl(value)
        canonical = str(url)
        if url.path == "/" and not value.endswith("/"):
            canonical = canonical.removesuffix("/")
        if (
            not re.fullmatch(r"(?:[a-z0-9._-]+|\[[a-f0-9:]+\])", url.host or "")
            or url.username is not None
            or url.password is not None
            or url.query is not None
            or url.fragment is not None
            or (url.scheme != "https" and url.host not in {"localhost", "127.0.0.1", "[::1]"})
            or value != canonical
        ):
            msg = "Expected a canonical HTTPS URI (HTTP allowed on loopback) without credentials"
            raise ValueError(msg)
        return value

    @field_validator("audience")
    @classmethod
    def canonical_endpoint(cls, value: str) -> str:
        """Use a concrete path that round-trips through the SDK metadata and HTTP router."""
        path = urlsplit(value).path
        if not re.fullmatch(r"(?:/[A-Za-z0-9._~-]+)+", path):
            msg = "Audience must be the canonical HTTP endpoint URI with a concrete resource path"
            raise ValueError(msg)
        return value

    @model_validator(mode="after")
    def consistent_trust(self) -> Self:
        """Reject ambiguous key selectors, scope names and subject bindings on startup."""
        if len({key.kid for key in self.public_keys}) != len(self.public_keys):
            msg = "Duplicate trusted key identifier"
            raise ValueError(msg)
        if len(set(self.required_scopes)) != len(self.required_scopes):
            msg = "Duplicate required scope"
            raise ValueError(msg)
        if any(binding.issuer != self.issuer for binding in self.subjects):
            msg = "Subject mapping does not belong to the configured issuer"
            raise ValueError(msg)
        if len({binding.subject for binding in self.subjects}) != len(self.subjects):
            msg = "Duplicate subject mapping"
            raise ValueError(msg)
        return self

    @property
    def resource_path(self) -> str:
        """Return the configured path for the MCP listener."""
        return urlsplit(self.audience).path
