# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""End-to-end publisher and recipient tests using generated release facts and keys."""

import base64
import hashlib
import json
import shutil
import socket
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

from datakeel import cli
from datakeel.cli.release_evidence import create_evidence, main, verify_package
from datakeel.core.datasheet_models import DatasheetDocument, DatasheetFact
from datakeel.core.delivery_models import DeliveryManifest
from datakeel.core.models import FileItem
from datakeel.core.release_evidence import AttachmentInput, CreateEvidence, VerifyEvidence
from datakeel.core.release_evidence_sign import (
    Envelope,
    Sha256,
    Statement,
    Subject,
    TrustedSigner,
    TrustPolicy,
)
from datakeel.delivery.attest_sign import sign_evidence
from datakeel.delivery.manifest import manifest_hash
from datakeel.lineage.exports import export_croissant

_FROZEN = datetime(2025, 9, 1, tzinfo=UTC)
_URL = "https://example.org/data"


@dataclass(frozen=True)
class Bundle:
    """One recipient-owned trust policy and a separate publisher's evidence request."""

    create: CreateEvidence
    verify: VerifyEvidence


def _credentials(manifest: DeliveryManifest, tmp_path: Path) -> tuple[Path, Path]:
    key = Ed25519PrivateKey.generate()
    key_path = tmp_path / "signing.pem"
    key_path.write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    policy = tmp_path / "policy.json"
    pub = key.public_key().public_bytes_raw()
    now = datetime.now(UTC)
    policy.write_text(
        TrustPolicy(
            version="operators-7",
            valid_from=now - timedelta(days=7),
            valid_until=now + timedelta(days=7),
            dataset_id=manifest.dataset_id,
            version_id=manifest.source_version,
            approved_public_urls=(_URL,),
            signers=(
                TrustedSigner(
                    keyid=hashlib.sha256(pub).hexdigest(),
                    publisher="Publisher One",
                    public_key=base64.b64encode(pub).decode("ascii"),
                ),
            ),
        ).model_dump_json()
    )
    return key_path, policy


def _sheet(manifest: DeliveryManifest, tmp_path: Path) -> Path:
    sheet = tmp_path / "sheet.json"
    fact = DatasheetFact(
        id="fact-01",
        chapter="collection",
        source_type="dataset_version",
        source_id=manifest.source_version,
        field="origin",
        value="Private annotation",
        recorded_at=_FROZEN,
    )
    sheet.write_text(
        DatasheetDocument(
            id="sheet-v1",
            created_at=_FROZEN,
            dataset_id=manifest.dataset_id,
            version_id=manifest.source_version,
            facts=(fact,),
            sections=(),
        ).model_dump_json()
    )
    return sheet


def _croissant(manifest: DeliveryManifest, tmp_path: Path) -> Path:
    croissant = tmp_path / "frozen-export.json"
    files = [
        FileItem(
            id=f"f{i}", filename=f"entry-{i}", path=file.path, size=file.size, sha256=file.sha256
        )
        for i, file in enumerate(manifest.files)
    ]
    croissant.write_text(
        export_croissant(
            {
                "id": manifest.dataset_id,
                "version": manifest.source_version,
                "base_url": "https://example.org",
                "created_at": _FROZEN,
            },
            files,
        ).model_dump_json()
    )
    return croissant


@pytest.fixture
def bundle(package: Path, tmp_path: Path) -> Bundle:
    """Freeze a real datasheet and Croissant export plus a provider statement with gaps."""
    manifest = DeliveryManifest.model_validate_json((package / "MANIFEST.json").read_bytes())
    key_path, policy = _credentials(manifest, tmp_path)
    provider = tmp_path / "statement.json"
    provider.write_text(
        json.dumps(
            {
                "release_id": manifest.release_id,
                "dataset_id": manifest.dataset_id,
                "version_id": manifest.source_version,
                "claims": [
                    {"field": "public_source_url", "value": _URL},
                    {"field": "model_name", "value": "Model One"},
                ],
            }
        )
    )
    review = tmp_path / "receipt.txt"
    review.write_bytes(b"Operator review record")
    create = CreateEvidence(
        package=package,
        sidecar=tmp_path / "evidence",
        private_key=key_path,
        frozen_at=_FROZEN,
        parent_sha256="a" * 64,
        datasheet=_sheet(manifest, tmp_path),
        croissant=_croissant(manifest, tmp_path),
        declaration=provider,
        attachments=(AttachmentInput(name="review", path=review),),
        review_evidence="review",
        approved_public_urls=(_URL,),
    )
    verify = VerifyEvidence(
        package=package, sidecar=create.sidecar, trust=policy, expected_release=manifest.release_id
    )
    return Bundle(create, verify)


def _verify_args(request: VerifyEvidence) -> list[str]:
    return [
        "datakeel",
        "reconcile",
        str(request.package),
        "--attestation",
        str(request.sidecar),
        "--expect-release",
        request.expected_release,
        "--trust",
        str(request.trust),
        "--json",
    ]


def test_reproducible_projection_offline(
    bundle: Bundle,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The actual CLI receipt and every sidecar byte reproduce across two runs."""

    def no_network(*_args: object, **_kwargs: object) -> None:
        pytest.fail("Offline evidence opened a network connection")

    monkeypatch.setattr(socket, "getaddrinfo", no_network)
    monkeypatch.setattr(socket.socket, "connect", no_network)
    original = bundle.create
    view = create_evidence(original)
    other = original.model_copy(update={"sidecar": original.sidecar.with_name("second")})
    create_evidence(other)
    assert {p.name: p.read_bytes() for p in original.sidecar.iterdir()} == {
        p.name: p.read_bytes() for p in other.sidecar.iterdir()
    }
    public = (original.sidecar / "public-draft.json").read_text()
    assert "Private annotation" not in public
    assert "127.0.0." not in public
    assert view.draft.status == "draft_with_gaps"
    assert {"training_window", "source_authorization"} <= set(view.draft.missing_fields)
    manifest = bundle.create.package / "MANIFEST.json"
    wire = json.loads((original.sidecar / "envelope.json").read_bytes())
    payload = json.loads(base64.b64decode(wire["payload"]))
    subjects = {s["name"]: s["digest"]["sha256"] for s in payload["subject"]}
    assert subjects["MANIFEST.json"] == hashlib.sha256(manifest.read_bytes()).hexdigest()
    assert subjects["MANIFEST.json"] != json.loads(manifest.read_bytes())["manifest_sha256"]
    assert subjects["attachment.review"] == hashlib.sha256(b"Operator review record").hexdigest()
    assert payload["predicate"]["parent_sha256"] == original.parent_sha256
    assert payload["predicate"]["publication_evidence"] is None
    assert payload["predicate"]["review_evidence"] == "review"
    monkeypatch.setattr(sys, "argv", _verify_args(bundle.verify))
    cli.main()
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["passed"]
    assert receipt["draft_status"] == "draft_with_gaps"
    assert len(receipt["reconciliation"]["categories"]) == 6
    assert receipt["attestation"]["signature_verified"]
    assert receipt["attestation"]["policy_version"] == "operators-7"
    assert receipt["attestation"]["publisher"] == "Publisher One"


@pytest.mark.parametrize(
    ("artifact", "legacy_passes"),
    [
        ("RECORDS.json", True),
        ("MANIFEST.json", True),
        ("public-draft.json", True),
        ("internal-index.json", True),
        ("datasheet.json", True),
        ("croissant.json", True),
        ("declaration.json", True),
        ("attachment.review", True),
        ("files/0.txt", False),
    ],
)
def test_changed_bytes_fail_recipient_cli(
    bundle: Bundle,
    artifact: str,
    *,
    legacy_passes: bool,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A single added byte can pass all six checks while invalidating a signed digest."""
    create_evidence(bundle.create)
    path = bundle.create.package / artifact
    if not path.is_file():
        path = bundle.create.sidecar / artifact
    with path.open("ab") as output:
        output.write(b" ")
    monkeypatch.setattr(sys, "argv", _verify_args(bundle.verify))
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    receipt = json.loads(capsys.readouterr().out)
    assert not receipt["passed"]
    assert receipt["reconciliation"]["passed"] == legacy_passes
    if legacy_passes:
        assert receipt["attestation"]["signature_verified"]
        assert not receipt["attestation"]["subjects_verified"]
        assert "digest mismatch" in receipt["error"]


def test_replay_extra_file_and_recipient_expectations(bundle: Bundle) -> None:
    """Preserve payloads across two self-consistent manifests and require exact release identity."""
    create_evidence(bundle.create)
    manifest_path = bundle.create.package / "MANIFEST.json"
    manifest = DeliveryManifest.model_validate_json(manifest_path.read_bytes())
    swapped = manifest.model_copy(update={"release_id": "another-release"})
    swapped = swapped.model_copy(update={"manifest_sha256": manifest_hash(swapped)})
    manifest_path.write_text(swapped.model_dump_json())
    replay = verify_package(bundle.verify)
    assert replay.reconciliation.passed
    assert not replay.passed
    assert "binding mismatch" in str(replay.error)
    manifest_path.write_text(manifest.model_dump_json(indent=2))
    for field in ("expected_dataset", "expected_version", "expected_release"):
        assert not verify_package(bundle.verify.model_copy(update={field: "other"})).passed
    (bundle.create.package / "unregistered.pub").write_bytes(b"unused key")
    extra = verify_package(bundle.verify)
    assert not extra.reconciliation.passed
    inventory = extra.reconciliation.categories[0]
    assert inventory.name == "file_count"
    assert not inventory.passed


@pytest.mark.parametrize("location", ["sidecar", "package", "symlink", "hardlink"])
def test_external_trust_location_is_mandatory(
    bundle: Bundle, tmp_path: Path, location: str
) -> None:
    """A sender-controlled or aliased policy never selects an authorized publisher."""
    create_evidence(bundle.create)
    if location in {"package", "sidecar"}:
        base = bundle.create.package if location == "package" else bundle.create.sidecar
        trust = base / "trust.json"
        shutil.copyfile(bundle.verify.trust, trust)
    else:
        trust = tmp_path / "alias"
        if location == "symlink":
            trust.symlink_to(bundle.verify.trust)
        else:
            trust.hardlink_to(bundle.verify.trust)
    with pytest.raises(ValueError, match=r"independent|single_link"):
        verify_package(bundle.verify.model_copy(update={"trust": trust}))


def test_atomic_creation_and_private_key_logs(
    bundle: Bundle,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Sensitive material stays outside the sidecar and failed signing leaves no staged output."""
    path = bundle.create.private_key
    marker = "synthetic confidential test value"
    path.write_text(marker)
    main_args = [
        str(bundle.create.package),
        "--private-key",
        str(path),
        "--output",
        str(bundle.create.sidecar),
        "--frozen-at",
        _FROZEN.isoformat(),
    ]
    with pytest.raises(SystemExit) as error:
        main(main_args)
    assert error.value.code != 0
    output = capsys.readouterr()
    assert "Ed25519" in output.err
    assert marker not in output.err + output.out
    assert not bundle.create.sidecar.exists()
    assert not list(tmp_path.glob(".datakeel-evidence-*"))
    target = bundle.create.model_copy(
        update={"attachments": (AttachmentInput(name="review", path=path),)}
    )
    with pytest.raises(ValueError, match="signing_key_is_not_an_artifact"):
        create_evidence(target)
    assert not target.sidecar.exists()
    target.sidecar.mkdir()
    sentinel = target.sidecar / "prior.txt"
    sentinel.write_text("existing")
    with pytest.raises(ValueError, match="output_already_exists"):
        create_evidence(target)
    assert sentinel.read_text() == "existing"


def test_standalone_creation_entrypoint(bundle: Bundle) -> None:
    """An installed module invocation emits a usable gap draft from package and key alone."""
    create = bundle.create
    process = subprocess.run(  # noqa: S603 -- Fixed module and generated local fixture paths.
        [
            sys.executable,
            "-m",
            "datakeel.cli.release_evidence",
            str(create.package),
            "--private-key",
            str(create.private_key),
            "--output",
            str(create.sidecar),
            "--frozen-at",
            _FROZEN.isoformat(),
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    assert process.stdout.strip() == "draft_with_gaps"
    assert verify_package(bundle.verify).passed


def test_rebuild_rejects_even_a_signed_unapproved_projection(bundle: Bundle) -> None:
    """A trusted key cannot turn an arbitrary public document into the v1 projection."""
    create_evidence(bundle.create)
    side = bundle.create.sidecar
    envelope = Envelope.model_validate_json((side / "envelope.json").read_bytes())
    original = Statement.model_validate_json(base64.b64decode(envelope.payload))
    replacement = b'{"status":"unreviewed","debug":"internal coordinates"}'
    (side / "public-draft.json").write_bytes(replacement)
    subjects = tuple(
        Subject(name=item.name, digest=Sha256(sha256=hashlib.sha256(replacement).hexdigest()))
        if item.name == "public-draft.json"
        else item
        for item in original.subject
    )
    (side / "envelope.json").write_bytes(
        sign_evidence(original.predicate, subjects, bundle.create.private_key.read_bytes())
    )
    report = verify_package(bundle.verify)
    assert not report.passed
    assert report.attestation is not None
    assert report.attestation.subjects_verified
    assert report.error == "signed_documents_disagree_with_evidence_projection"


@pytest.mark.parametrize("field", ["declaration", "review_evidence", "payload"])
def test_unsignable_inputs_never_publish(bundle: Bundle, field: str) -> None:
    """Creation rejects a private URL, unbound authority reference or corrupt package."""
    create = bundle.create
    if field == "declaration":
        assert create.declaration
        raw = json.loads(create.declaration.read_bytes())
        raw["claims"] = [{"field": "public_source_url", "value": "https://portal.internal/secret"}]
        create.declaration.write_text(json.dumps(raw))
        message = "Unsafe public source"
    elif field == "review_evidence":
        create = create.model_copy(update={"review_evidence": "absent"})
        message = "unknown_review_or_publication_evidence"
    else:
        (create.package / "files/0.txt").write_text("corrupted")
        message = "six_category_reconciliation_failed"
    with pytest.raises(ValueError, match=message):
        create_evidence(create)
    assert not create.sidecar.exists()


def test_no_implicit_downgrade_or_external_manifest(
    bundle: Bundle, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Partial trust options fail even when ordinary six-category verification would pass."""
    for options in (
        ["--trust", str(bundle.verify.trust)],
        ["--attestation", str(bundle.create.sidecar)],
        [
            *_verify_args(bundle.verify)[3:],
            "--manifest",
            str(bundle.create.package / "MANIFEST.json"),
        ],
    ):
        monkeypatch.setattr(
            sys, "argv", ["datakeel", "reconcile", str(bundle.create.package), *options, "--json"]
        )
        with pytest.raises(SystemExit) as exc:
            cli.main()
        assert exc.value.code == 2
        assert json.loads(capsys.readouterr().out)["error"] == "invalid_attestation"


@pytest.mark.parametrize("filename", ["RECORDS.json", "MANIFEST.json"])
def test_ambiguous_package_json_is_not_signed(bundle: Bundle, filename: str) -> None:
    """JSON ignored by conventional duplicate-key readers is rejected before publication."""
    path = bundle.create.package / filename
    path.write_bytes(path.read_bytes().replace(b"{", b'{"metadata":{},', 1))
    with pytest.raises(ValueError, match="Duplicate JSON"):
        create_evidence(bundle.create)
    assert not bundle.create.sidecar.exists()


def test_legacy_six_category_json_survives_extra_sidecar_members(
    bundle: Bundle, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Ordinary verification retains its original JSON contract and detects unsigned extras."""
    create_evidence(bundle.create)
    disallowed = bundle.create.package / "envelope.json"
    shutil.copyfile(bundle.create.sidecar / disallowed.name, disallowed)
    monkeypatch.setattr(
        sys, "argv", ["datakeel", "reconcile", str(bundle.create.package), "--json"]
    )
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    report = json.loads(capsys.readouterr().out)
    assert set(report) == {"id", "release_id", "created_at", "passed", "categories"}
    assert [category["name"] for category in report["categories"]] == [
        "file_count",
        "bytes",
        "hashes",
        "annotations",
        "metadata",
        "lineage",
    ]
    assert any(diff["reason"] == "extra_file" for diff in report["categories"][0]["differences"])
