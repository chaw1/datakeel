# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Sign frozen evidence and authenticate its exact bytes against a recipient's local policy."""

import base64
import hashlib
from datetime import UTC, datetime

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from datakeel.core.release_evidence_sign import (
    PAYLOAD_TYPE,
    PREDICATE_TYPE,
    STATEMENT_TYPE,
    Envelope,
    EnvelopeSignature,
    EvidencePredicate,
    ReleaseIdentity,
    SignedPredicate,
    Statement,
    Subject,
    TrustedSigner,
    TrustPolicy,
    TrustReceipt,
)
from datakeel.core.release_evidence_sign_json import (
    AttestationError,
    bounded_document,
    canonical_document,
    parse_document,
)


class AuthenticatedMismatchError(AttestationError):
    """Attach the independent check results available after successful authentication."""

    def __init__(self, message: str, receipt: TrustReceipt) -> None:
        """Preserve policy and signature results alongside an explicit failure reason."""
        super().__init__(message)
        self.receipt = receipt


def _pae(payload_type: str, payload: bytes) -> bytes:
    media_type = payload_type.encode("utf-8")
    return b" ".join(
        (
            b"DSSEv1",
            str(len(media_type)).encode("ascii"),
            media_type,
            str(len(payload)).encode("ascii"),
            payload,
        )
    )


def _encode(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _decode(text: str) -> bytes:
    # DSSE permits both the standard and URL-safe alphabets.
    try:
        padded = text + "=" * (-len(text) % 4)
        return base64.b64decode(padded, altchars=b"-_", validate=True)
    except ValueError:
        message = "Invalid evidence base64 encoding"
        raise AttestationError(message) from None


def _sorted_subjects(subjects: tuple[Subject, ...]) -> tuple[Subject, ...]:
    if not subjects or len({item.name for item in subjects}) != len(subjects):
        message = "Expected unambiguous, nonempty evidence subjects"
        raise AttestationError(message)
    return tuple(sorted(subjects, key=lambda item: item.name))


def _private_key(key_data: bytes) -> Ed25519PrivateKey:
    try:
        key = load_pem_private_key(bounded_document(key_data), password=None)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        key = None
    if not isinstance(key, Ed25519PrivateKey):
        message = "Signing requires an Ed25519 private key in unencrypted PEM format"
        raise AttestationError(message)
    return key


def sign_evidence(
    predicate: EvidencePredicate, subjects: tuple[Subject, ...], private_pem: bytes
) -> bytes:
    """Create a DSSE envelope using the operator's offline Ed25519 key."""
    key = _private_key(private_pem)
    keyid = hashlib.sha256(key.public_key().public_bytes_raw()).hexdigest()
    signed = SignedPredicate(
        **predicate.model_dump(exclude={"signer_keyid", "signature_algorithm"}),
        signer_keyid=keyid,
        signature_algorithm="Ed25519",
    )
    statement = Statement(
        _type=STATEMENT_TYPE,
        predicateType=PREDICATE_TYPE,
        subject=_sorted_subjects(subjects),
        predicate=signed,
    )
    payload = canonical_document(statement)
    signature = EnvelopeSignature(
        keyid=keyid,
        sig=_encode(key.sign(_pae(PAYLOAD_TYPE, payload))),
    )
    return canonical_document(
        Envelope(payloadType=PAYLOAD_TYPE, payload=_encode(payload), signatures=(signature,))
    )


def _authorized_signer(policy: TrustPolicy, keyid: str, now: datetime) -> TrustedSigner:
    if not policy.valid_from <= now < policy.valid_until:
        message = "Trust policy is outside its validity interval"
        raise AttestationError(message)
    signers = {signer.keyid: signer for signer in policy.signers}
    if len(signers) != len(policy.signers) or keyid not in signers:
        message = "Trust policy does not unambiguously authorize this signer"
        raise AttestationError(message)
    return signers[keyid]


def _authenticate(envelope: Envelope, signer: TrustedSigner) -> Statement:
    key_bytes = _decode(signer.public_key)
    if hashlib.sha256(key_bytes).hexdigest() != signer.keyid:
        message = "Trust policy key fingerprint mismatch"
        raise AttestationError(message)
    payload = _decode(envelope.payload)
    try:
        key = Ed25519PublicKey.from_public_bytes(key_bytes)
        key.verify(_decode(envelope.signatures[0].sig), _pae(envelope.payload_type, payload))
    except (ValueError, InvalidSignature, UnsupportedAlgorithm):
        message = "Ed25519 signature verification failed"
        raise AttestationError(message) from None
    statement = parse_document(Statement, payload)
    if statement.predicate.signer_keyid != signer.keyid:
        message = "Signed publisher fingerprint does not match the authorized signing key"
        raise AttestationError(message)
    return statement


def verify_evidence(
    envelope: bytes,
    trust: bytes,
    expected_release: str | ReleaseIdentity,
    actual: ReleaseIdentity,
    subjects: tuple[Subject, ...],
    *,
    now: datetime | None = None,
) -> TrustReceipt:
    """Authenticate original payload bytes, enforce recipient policy, then compare all subjects."""
    wire = parse_document(Envelope, envelope)
    if wire.payload_type != PAYLOAD_TYPE:
        message = "Unsupported DSSE payloadType"
        raise AttestationError(message)
    policy = parse_document(TrustPolicy, trust)
    signer = _authorized_signer(policy, wire.signatures[0].keyid, now or datetime.now(UTC))
    statement = _authenticate(wire, signer)
    matches_recipient = (
        actual == expected_release
        if isinstance(expected_release, ReleaseIdentity)
        else actual.release_id == expected_release
    )
    identity_verified = (
        matches_recipient
        and actual.dataset_id == policy.dataset_id
        and actual.version_id == policy.version_id
        and statement.predicate.release == actual
    )
    disclosure_verified = set(statement.predicate.approved_public_urls).issubset(
        policy.approved_public_urls
    )
    try:
        subjects_verified = _sorted_subjects(statement.subject) == _sorted_subjects(subjects)
    except AttestationError:
        subjects_verified = False
    receipt = TrustReceipt(
        publisher=signer.publisher,
        keyid=signer.keyid,
        policy_version=policy.version,
        valid_from=policy.valid_from,
        valid_until=policy.valid_until,
        predicate=statement.predicate,
        identity_verified=identity_verified,
        disclosure_policy_verified=disclosure_verified,
        subjects_verified=subjects_verified,
    )
    if not identity_verified:
        message = "Release, dataset or version binding mismatch"
        raise AuthenticatedMismatchError(message, receipt)
    if not disclosure_verified:
        message = "Public source outside the recipient trust policy"
        raise AuthenticatedMismatchError(message, receipt)
    if not subjects_verified:
        message = "Evidence subject inventory or exact byte digest mismatch"
        raise AuthenticatedMismatchError(message, receipt)
    return receipt
