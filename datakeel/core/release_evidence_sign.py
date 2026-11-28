# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Wire contracts for an offline Datakeel in-toto statement and its independent trust list."""

from typing import Annotated, Literal

from pydantic import AwareDatetime, Field

from datakeel.core.models import BoundaryModel

Identifier = Annotated[str, Field(min_length=1, max_length=512)]
HexDigest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
ApprovedUrls = Annotated[tuple[Annotated[str, Field(max_length=2048)], ...], Field(max_length=1000)]

PAYLOAD_TYPE = "application/vnd.in-toto+json"
STATEMENT_TYPE = "https://in-toto.io/Statement/v1"
PREDICATE_TYPE = "https://datakeel.jiawis.com/attestations/release-evidence/v1"


class ReleaseIdentity(BoundaryModel):
    """Bind three independent identifiers to the delivered bytes."""

    release_id: Identifier
    dataset_id: Identifier
    version_id: Identifier


class EvidencePredicate(BoundaryModel):
    """Identify the frozen release, supplied parent digest and disclosure approvals."""

    release: ReleaseIdentity
    frozen_at: AwareDatetime
    parent_sha256: HexDigest | None = None
    approved_public_urls: ApprovedUrls = ()
    review_evidence: Identifier | None = None
    publication_evidence: Identifier | None = None


class SignedPredicate(EvidencePredicate):
    """Record the cryptographic signer independently of human authorization references."""

    signature_algorithm: Literal["Ed25519"]
    signer_keyid: HexDigest


class Sha256(BoundaryModel):
    """Encode the SHA-256 of an artifact's exact bytes as lowercase hexadecimal."""

    sha256: HexDigest


class Subject(BoundaryModel):
    """Name one immutable artifact within this release evidence bundle."""

    name: Annotated[str, Field(min_length=1, max_length=4096)]
    digest: Sha256


class Statement(BoundaryModel):
    """Bind exact version-one in-toto and Datakeel type URIs to signed subjects."""

    statement_type: Literal["https://in-toto.io/Statement/v1"] = Field(alias="_type")
    predicate_type: Literal["https://datakeel.jiawis.com/attestations/release-evidence/v1"] = Field(
        alias="predicateType"
    )
    subject: Annotated[tuple[Subject, ...], Field(min_length=1)]
    predicate: SignedPredicate


class EnvelopeSignature(BoundaryModel):
    """Carry a key lookup hint alongside the Ed25519 signature."""

    keyid: HexDigest
    sig: Annotated[str, Field(min_length=1, max_length=128)]


class Envelope(BoundaryModel):
    """Transport a single DSSE signature and the exact serialized statement."""

    payload_type: Annotated[str, Field(min_length=1, max_length=128)] = Field(alias="payloadType")
    payload: str
    signatures: tuple[EnvelopeSignature]


class TrustedSigner(BoundaryModel):
    """Authorize a public key and attach its recipient-known publisher name."""

    keyid: HexDigest
    public_key: Annotated[str, Field(min_length=1, max_length=64)]
    publisher: Identifier


class TrustPolicy(BoundaryModel):
    """Scope an independently supplied, time-limited trust list to one dataset version."""

    version: Identifier
    valid_from: AwareDatetime
    valid_until: AwareDatetime
    dataset_id: Identifier
    version_id: Identifier
    signers: Annotated[tuple[TrustedSigner, ...], Field(min_length=1, max_length=1000)]
    approved_public_urls: ApprovedUrls = ()


class TrustReceipt(BoundaryModel):
    """Record authentication and independent comparisons against the local recipient policy."""

    signature_verified: Literal[True] = True
    trusted_publisher: Literal[True] = True
    subjects_verified: bool
    identity_verified: bool
    disclosure_policy_verified: bool
    publisher: str
    keyid: HexDigest
    policy_version: str
    valid_from: AwareDatetime
    valid_until: AwareDatetime
    revocation: Literal["offline-trust-list-only"] = "offline-trust-list-only"
    predicate: SignedPredicate
