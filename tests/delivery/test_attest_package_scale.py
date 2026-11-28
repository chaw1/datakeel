# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise the signing and verification package path on an actual 256 MiB object."""

import base64
import hashlib
import json
import resource
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

from datakeel.cli.release_evidence import create_evidence, verify_package
from datakeel.core.delivery_models import DeliveryManifest
from datakeel.core.release_evidence import CreateEvidence, VerifyEvidence
from datakeel.core.release_evidence_sign import TrustedSigner, TrustPolicy
from datakeel.delivery.manifest import manifest_hash

_MIB = 1024**2
_PAYLOAD_SIZE = 256 * _MIB


def _roundtrip(package: Path) -> None:
    now = datetime.now(UTC)
    key = Ed25519PrivateKey.generate()
    pem = package.parent / "signing.pem"
    pem.write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    raw = key.public_key().public_bytes_raw()
    signer = TrustedSigner(
        keyid=hashlib.sha256(raw).hexdigest(),
        public_key=base64.b64encode(raw).decode("ascii"),
        publisher="Generated scale fixture",
    )
    policy = TrustPolicy(
        version="fixture",
        valid_from=now - timedelta(days=1),
        valid_until=now + timedelta(days=1),
        dataset_id="dataset-one",
        version_id="version-one",
        signers=(signer,),
    )
    trust = package.parent / "trust.json"
    trust.write_text(policy.model_dump_json())
    side = package.parent / "evidence"
    create_evidence(CreateEvidence(package=package, sidecar=side, private_key=pem, frozen_at=now))
    report = verify_package(
        VerifyEvidence(package=package, sidecar=side, trust=trust, expected_release="release-one")
    )
    assert report.passed, report.error
    assert report.attestation is not None
    assert report.attestation.signature_verified
    assert report.reconciliation.passed
    assert len(report.reconciliation.categories) == 6


def _peak_rss(package: Path | None) -> int:
    args = [sys.executable, "-m", "tests.delivery.test_attest_package_scale"]
    if package:
        args.append(str(package))
    result = subprocess.run(  # noqa: S603 -- Fixed module and locally generated fixture path.
        args, check=False, capture_output=True, text=True, timeout=120
    )
    assert result.returncode == 0, result.stderr
    return int(result.stdout)


def test_large_package_streams_below_64_mib_increment(package: Path) -> None:
    """Compare fresh workers with identical imports and stream all 256 MiB through six checks."""
    raw = (package / "MANIFEST.json").read_bytes()
    manifest = DeliveryManifest.model_validate_json(raw)
    first, second = manifest.files
    block = bytes(range(256)) * (_MIB // 256)
    digest = hashlib.sha256()
    with (package / first.path).open("wb") as output:
        for _ in range(_PAYLOAD_SIZE // _MIB):
            output.write(block)
            digest.update(block)
    first = first.model_copy(update={"size": _PAYLOAD_SIZE, "sha256": digest.hexdigest()})
    manifest = manifest.model_copy(
        update={"files": (first, second), "total_bytes": first.size + second.size}
    )
    manifest = manifest.model_copy(update={"manifest_sha256": manifest_hash(manifest)})
    (package / "MANIFEST.json").write_text(manifest.model_dump_json())
    baseline = _peak_rss(None)
    measured = _peak_rss(package)
    sys.stdout.write(
        json.dumps({"baseline_rss_bytes": baseline, "peak_rss_bytes": measured}) + "\n"
    )
    assert measured - baseline < 64 * _MIB


if __name__ == "__main__":
    if len(sys.argv) > 1:
        _roundtrip(Path(sys.argv[1]))
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    sys.stdout.write(str(peak if sys.platform == "darwin" else peak * 1024) + "\n")
