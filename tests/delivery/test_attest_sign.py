# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Independent DSSE wire checks, trust policy decisions and bounded document decoding."""

import base64
import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

from datakeel.core.release_evidence_sign import (
    EvidencePredicate,
    ReleaseIdentity,
    Sha256,
    Subject,
    TrustedSigner,
    TrustPolicy,
)
from datakeel.core.release_evidence_sign_json import (
    DOCUMENT_LIMIT,
    AttestationError,
    canonical_document,
    parse_document,
)
from datakeel.delivery.attest_sign import AuthenticatedMismatchError, sign_evidence, verify_evidence

NOW = datetime(2026, 7, 15, tzinfo=UTC)
RELEASE = ReleaseIdentity(release_id="release-1", version_id="version-1", dataset_id="ds-1")
PREDICATE = EvidencePredicate(release=RELEASE, frozen_at=NOW, parent_sha256="f" * 64)
SUBJECTS = (
    Subject(name="package/MANIFEST.json", digest=Sha256(sha256="a" * 64)),
    Subject(name="package/RECORDS.json", digest=Sha256(sha256="b" * 64)),
)
PUBLIC_URL = "https://example.org/catalog"


def _pem(key: Ed25519PrivateKey) -> bytes:
    return key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())


def _policy(key: Ed25519PrivateKey) -> TrustPolicy:
    raw = key.public_key().public_bytes_raw()
    signer = TrustedSigner(
        publisher="Local release team",
        keyid=hashlib.sha256(raw).hexdigest(),
        public_key=base64.b64encode(raw).decode("ascii"),
    )
    return TrustPolicy(
        version="registry-7",
        valid_from=NOW - timedelta(days=1),
        valid_until=NOW + timedelta(days=1),
        dataset_id=RELEASE.dataset_id,
        version_id=RELEASE.version_id,
        signers=(signer,),
    )


def _reference_pae(payload: bytes) -> bytes:
    return b"DSSEv1 28 application/vnd.in-toto+json %d " % len(payload) + payload


def test_dsse_interoperability_and_stable_statement() -> None:
    """A separate wire decoder verifies DSSE PAE over exact, deterministic UTF-8 bytes."""
    key = Ed25519PrivateKey.generate()
    policy = _policy(key)
    predicate = PREDICATE.model_copy(
        update={"review_evidence": "review", "publication_evidence": "approval"}
    )
    envelope = sign_evidence(predicate, SUBJECTS, _pem(key))
    assert envelope == sign_evidence(predicate, tuple(reversed(SUBJECTS)), _pem(key))
    wire = json.loads(envelope)
    payload = base64.b64decode(wire["payload"])
    key.public_key().verify(base64.b64decode(wire["signatures"][0]["sig"]), _reference_pae(payload))
    statement = json.loads(payload)
    assert statement["_type"] == "https://in-toto.io/Statement/v1"
    assert (
        statement["predicateType"] == "https://datakeel.jiawis.com/attestations/release-evidence/v1"
    )
    assert statement["predicate"]["release"] == RELEASE.model_dump()
    assert statement["predicate"]["signer_keyid"] == policy.signers[0].keyid
    assert statement["predicate"]["review_evidence"] == "review"
    assert statement["predicate"]["publication_evidence"] == "approval"
    assert [item["digest"]["sha256"] for item in statement["subject"]] == ["a" * 64, "b" * 64]

    # Sign an independently formatted payload, then verify its original wire bytes.
    alternate = json.dumps(statement, indent=2).encode()
    wire["payload"] = base64.urlsafe_b64encode(alternate).decode("ascii").rstrip("=")
    sig = key.sign(_reference_pae(alternate))
    wire["signatures"][0]["sig"] = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
    got = verify_evidence(
        json.dumps(wire).encode(),
        canonical_document(policy),
        RELEASE.release_id,
        RELEASE,
        SUBJECTS,
        now=NOW,
    )
    assert got.signature_verified
    assert got.trusted_publisher
    assert got.subjects_verified
    assert got.identity_verified
    assert got.disclosure_policy_verified
    assert (got.policy_version, got.valid_from, got.valid_until) == (
        policy.version,
        policy.valid_from,
        policy.valid_until,
    )
    assert got.publisher == "Local release team"
    assert got.predicate.parent_sha256 == "f" * 64
    assert got.revocation == "offline-trust-list-only"


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (
            lambda p: p.model_copy(
                update={"signers": _policy(Ed25519PrivateKey.generate()).signers}
            ),
            "authorize",
        ),
        (lambda p: p.model_copy(update={"signers": p.signers * 2}), "authorize"),
        (lambda p: p.model_copy(update={"valid_from": NOW + timedelta(seconds=1)}), "validity"),
        (lambda p: p.model_copy(update={"valid_until": NOW}), "validity"),
        (lambda p: p.model_copy(update={"dataset_id": "ds-2"}), "binding"),
        (lambda p: p.model_copy(update={"version_id": "version-2"}), "binding"),
    ],
)
def test_policy_rejects_wrong_scope_key_or_time(
    change: Callable[[TrustPolicy], TrustPolicy], reason: str
) -> None:
    """Independently supplied policy controls publication authority and validity at receipt."""
    key = Ed25519PrivateKey.generate()
    envelope = sign_evidence(PREDICATE, SUBJECTS, _pem(key))
    with pytest.raises(AttestationError, match=reason):
        verify_evidence(
            envelope,
            canonical_document(change(_policy(key))),
            RELEASE.release_id,
            RELEASE,
            SUBJECTS,
            now=NOW,
        )


def test_release_replay_and_subject_substitution() -> None:
    """Require both immutable package identity and the complete signed subject set."""
    key = Ed25519PrivateKey.generate()
    envelope = sign_evidence(PREDICATE, SUBJECTS, _pem(key))
    policy = canonical_document(_policy(key))
    with pytest.raises(AttestationError, match="binding"):
        verify_evidence(envelope, policy, "release-2", RELEASE, SUBJECTS, now=NOW)
    replay = RELEASE.model_copy(update={"release_id": "release-2"})
    with pytest.raises(AttestationError, match="binding"):
        verify_evidence(envelope, policy, replay.release_id, replay, SUBJECTS, now=NOW)
    for actual in (SUBJECTS[1:], (*SUBJECTS, SUBJECTS[0])):
        with pytest.raises(AttestationError, match="subject"):
            verify_evidence(envelope, policy, RELEASE.release_id, RELEASE, actual, now=NOW)
    extra = Subject(name="extra", digest=SUBJECTS[0].digest)
    with pytest.raises(AttestationError, match="subject"):
        verify_evidence(envelope, policy, RELEASE.release_id, RELEASE, (*SUBJECTS, extra), now=NOW)
    changed = Subject(name=SUBJECTS[0].name, digest=SUBJECTS[1].digest)
    with pytest.raises(AttestationError, match="subject"):
        verify_evidence(
            envelope, policy, RELEASE.release_id, RELEASE, (changed, SUBJECTS[1]), now=NOW
        )


def test_envelope_changes_and_embedded_key() -> None:
    """Reject altered PAE inputs, unsigned key material and ambiguous signature lists."""
    key = Ed25519PrivateKey.generate()
    raw = sign_evidence(PREDICATE, SUBJECTS, _pem(key))
    policy = canonical_document(_policy(key))
    wire = json.loads(raw)
    changes = (
        ({"payloadType": "application/json"}, "payloadType"),
        ({"payload": base64.b64encode(b"{}").decode("ascii")}, "signature"),
        ({"payload": "!"}, "base64"),
        ({"signatures": []}, "fields"),
        ({"signatures": wire["signatures"] * 2}, "fields"),
        ({"publicKey": _policy(key).signers[0].public_key}, "fields"),
    )
    for change, reason in changes:
        with pytest.raises(AttestationError, match=reason):
            verify_evidence(
                json.dumps(wire | change).encode(),
                policy,
                RELEASE.release_id,
                RELEASE,
                SUBJECTS,
                now=NOW,
            )
    third_party = _policy(Ed25519PrivateKey.generate()).signers[0]
    wire["signatures"][0]["keyid"] = third_party.keyid
    with pytest.raises(AttestationError, match="authorize"):
        verify_evidence(
            json.dumps(wire).encode(), policy, RELEASE.release_id, RELEASE, SUBJECTS, now=NOW
        )


def test_authenticated_unrecognized_statement_and_signer_relabel() -> None:
    """Require signed type URIs and signing identity even on otherwise valid signatures."""
    key = Ed25519PrivateKey.generate()
    raw = sign_evidence(PREDICATE, SUBJECTS, _pem(key))
    wire = json.loads(raw)
    policy = canonical_document(_policy(key))
    good = json.loads(base64.b64decode(wire["payload"]))
    changes = (
        (good | {"_type": "v0"}, "fields"),
        (good | {"predicateType": "v0"}, "fields"),
        ({k: v for k, v in good.items() if k != "_type"}, "fields"),
        (good | {"predicate": good["predicate"] | {"signer_keyid": "0" * 64}}, "fingerprint"),
    )
    for invalid, reason in changes:
        payload = json.dumps(invalid).encode()
        wire["payload"] = base64.b64encode(payload).decode("ascii")
        wire["signatures"][0]["sig"] = base64.b64encode(key.sign(_reference_pae(payload))).decode()
        with pytest.raises(AttestationError, match=reason):
            verify_evidence(
                json.dumps(wire).encode(),
                policy,
                RELEASE.release_id,
                RELEASE,
                SUBJECTS,
                now=NOW,
            )


def test_public_sources_require_recipient_approval() -> None:
    """A valid signer cannot add a public source outside the recipient's approved set."""
    key = Ed25519PrivateKey.generate()
    predicate = PREDICATE.model_copy(update={"approved_public_urls": (PUBLIC_URL,)})
    raw = sign_evidence(predicate, SUBJECTS, _pem(key))
    policy = _policy(key)
    with pytest.raises(AttestationError, match="Public source"):
        verify_evidence(
            raw, canonical_document(policy), RELEASE.release_id, RELEASE, SUBJECTS, now=NOW
        )
    approved = policy.model_copy(update={"approved_public_urls": (PUBLIC_URL,)})
    got = verify_evidence(
        raw, canonical_document(approved), RELEASE.release_id, RELEASE, SUBJECTS, now=NOW
    )
    assert got.predicate.approved_public_urls == (PUBLIC_URL,)


def test_false_public_key_fingerprint_is_rejected() -> None:
    """Select by hint, then verify the actual fingerprint and key."""
    key = Ed25519PrivateKey.generate()
    raw = sign_evidence(PREDICATE, SUBJECTS, _pem(key))
    policy = _policy(key)
    other = _policy(Ed25519PrivateKey.generate()).signers[0]
    wrong = other.model_copy(update={"keyid": policy.signers[0].keyid})
    trust = policy.model_copy(update={"signers": (wrong,)})
    with pytest.raises(AttestationError, match="fingerprint"):
        verify_evidence(
            raw, canonical_document(trust), RELEASE.release_id, RELEASE, SUBJECTS, now=NOW
        )


@pytest.mark.parametrize(
    "raw",
    [
        b'{"sha256":"x","sha256":"y"}',
        b'{"x":NaN}',
        b'{"x":1e999}',
        b'{"sha256":"x"}',
        b'{"x":Infinity}',
        b"x" * (DOCUMENT_LIMIT + 1),
    ],
    ids=["duplicate", "nan", "overflow", "bad-sha", "infinity", "limit"],
)
def test_reject_ambiguous_oversize_or_malformed_document(raw: bytes) -> None:
    """Stop ambiguous, oversized or invalid documents at the typed boundary."""
    with pytest.raises(AttestationError):
        parse_document(Sha256, raw)


def test_reject_invalid_private_key_without_echo(caplog: pytest.LogCaptureFixture) -> None:
    """Key decoding failures expose only a constant diagnostic."""
    secret_marker = b"generated-secret-fixture-marker"
    with pytest.raises(AttestationError, match="Ed25519 private key") as error:
        sign_evidence(PREDICATE, SUBJECTS, secret_marker)
    assert secret_marker.decode() not in str(error.value) + caplog.text


def test_existing_delivery_json_has_its_own_budget() -> None:
    """Package documents can use a higher preflight quota while sidecar inputs retain 4 MiB."""
    digest = Sha256(sha256="f" * 64)
    raw = canonical_document(digest) + b" " * DOCUMENT_LIMIT
    with pytest.raises(AttestationError, match="byte limit"):
        parse_document(Sha256, raw)
    assert parse_document(Sha256, raw, limit=16 * 1024**2) == digest


@pytest.mark.parametrize(
    ("identity", "disclosure", "subjects"),
    [
        (False, True, True),
        (True, False, True),
        (True, True, False),
        (False, False, False),
    ],
)
def test_authenticated_mismatch_preserves_independent_results(
    *,
    identity: bool,
    disclosure: bool,
    subjects: bool,
) -> None:
    """A signature from a trusted publisher may accompany any combination of mismatches."""
    key = Ed25519PrivateKey.generate()
    predicate = PREDICATE.model_copy(update={"approved_public_urls": (PUBLIC_URL,)})
    raw = sign_evidence(predicate, SUBJECTS, _pem(key))
    policy = _policy(key).model_copy(
        update={"approved_public_urls": (PUBLIC_URL,) if disclosure else ()}
    )
    expected = RELEASE.release_id if identity else "other-release"
    with pytest.raises(AuthenticatedMismatchError) as failure:
        verify_evidence(
            raw,
            canonical_document(policy),
            expected,
            RELEASE,
            SUBJECTS if subjects else SUBJECTS[:1],
            now=NOW,
        )
    receipt = failure.value.receipt
    assert receipt.signature_verified
    assert receipt.trusted_publisher
    assert receipt.identity_verified is identity
    assert receipt.disclosure_policy_verified is disclosure
    assert receipt.subjects_verified is subjects


def test_explicit_scope_and_policy_scope_are_checked_independently() -> None:
    """Either recipient identity source can reject an otherwise authentic release."""
    key = Ed25519PrivateKey.generate()
    raw = sign_evidence(PREDICATE, SUBJECTS, _pem(key))
    policy = _policy(key)
    other = RELEASE.model_copy(update={"dataset_id": "second-dataset"})
    wrong_policy = policy.model_copy(update={"dataset_id": "second-dataset"})
    for requested, trusted in ((other, policy), (RELEASE, wrong_policy)):
        with pytest.raises(AuthenticatedMismatchError) as failure:
            verify_evidence(
                raw, canonical_document(trusted), requested, RELEASE, SUBJECTS[:1], now=NOW
            )
        assert not failure.value.receipt.identity_verified
        assert not failure.value.receipt.subjects_verified
        assert failure.value.receipt.signature_verified
