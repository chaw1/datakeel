# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Create and independently verify an offline release sidecar."""

import argparse
import hashlib
import json
import tarfile
from pathlib import Path

from rich.console import Console

from datakeel.core.delivery_models import DeliveryManifest, DeliveryRecords, ReconcileReport
from datakeel.core.errors import DatakeelError, ValidationError
from datakeel.core.models import BoundaryModel
from datakeel.core.release_evidence import (
    MAX_ATTACHMENTS,
    AttachmentInput,
    CreateEvidence,
    EvidenceInputError,
    VerifyEvidence,
)
from datakeel.core.release_evidence_facts import ReceiptMeasurements, TransparencyEvidence
from datakeel.core.release_evidence_sign import (
    EvidencePredicate,
    ReleaseIdentity,
    Sha256,
    Subject,
    TrustReceipt,
)
from datakeel.core.release_evidence_sign_json import (
    DOCUMENT_LIMIT,
    AttestationError,
    canonical_document,
    parse_document,
)
from datakeel.datasheets.transparency import build_transparency
from datakeel.delivery.attest_artifacts import (
    ATTACHMENT_LIMIT,
    DRAFT,
    ENVELOPE,
    INDEX,
    SIDE_LIMIT,
    inventory,
    projection_inputs,
    publication,
    read_document,
    read_signing_key,
    separate_locations,
    stage_inputs,
    write_document,
)
from datakeel.delivery.attest_package import PackageLimits, package_snapshot
from datakeel.delivery.attest_sign import AuthenticatedMismatchError, sign_evidence, verify_evidence
from datakeel.delivery.manifest import file_hash
from datakeel.delivery.reconcile import reconcile

_SIDE_LIMITS = PackageLimits(
    members=MAX_ATTACHMENTS + 6,
    file_bytes=ATTACHMENT_LIMIT,
    total_bytes=SIDE_LIMIT,
    flat=True,
    document_bytes=DOCUMENT_LIMIT,
    document_names=frozenset(
        {ENVELOPE, INDEX, DRAFT, "declaration.json", "datasheet.json", "croissant.json"}
    ),
)
_FAILURES = (DatakeelError, ValueError, OSError, tarfile.TarError, RecursionError)


class AttestedReport(BoundaryModel):
    """Expose content reconciliation independently of trust and disclosure completeness."""

    passed: bool
    reconciliation: ReconcileReport
    attestation: TrustReceipt | None = None
    draft_status: str | None = None
    error: str | None = None


def _identity(manifest: DeliveryManifest) -> ReleaseIdentity:
    return ReleaseIdentity(
        release_id=manifest.release_id,
        dataset_id=manifest.dataset_id,
        version_id=manifest.source_version,
    )


def _manifest(root: Path) -> DeliveryManifest:
    return parse_document(
        DeliveryManifest,
        (root / "MANIFEST.json").read_bytes(),
        limit=PackageLimits().document_bytes,
    )


def _subjects(root: Path, side: Path) -> tuple[Subject, ...]:
    paths = [root / "MANIFEST.json", root / "RECORDS.json"]
    paths.extend(p for p in side.iterdir() if p.name != ENVELOPE)
    return tuple(Subject(name=p.name, digest=Sha256(sha256=file_hash(p))) for p in paths)


def _project(
    root: Path, side: Path, manifest: DeliveryManifest, predicate: EvidencePredicate
) -> TransparencyEvidence:
    raw = (root / "RECORDS.json").read_bytes()
    records = parse_document(DeliveryRecords, raw, limit=PackageLimits().document_bytes)
    measurements = ReceiptMeasurements(
        sha256=hashlib.sha256(raw).hexdigest(),
        file_count=len(records.files),
        annotation_count=sum(x.annotation_count for x in records.files),
        label_count=sum(x.label_count for x in records.files),
    )
    inputs = projection_inputs(side, predicate.approved_public_urls, measurements)
    names = {a.name for a in inputs.attachments}
    refs = (predicate.review_evidence, predicate.publication_evidence)
    if any(ref is not None and ref not in names for ref in refs):
        message = "unknown_review_or_publication_evidence"
        raise EvidenceInputError(message)
    return build_transparency(manifest, file_hash(root / "MANIFEST.json"), inputs)


def create_evidence(request: CreateEvidence) -> TransparencyEvidence:
    """Reconcile one private package snapshot and atomically sign its evidence."""
    key = separate_locations(request.package, request.sidecar, request.private_key)
    with package_snapshot(request.package) as root, publication(request.sidecar) as side:
        if not reconcile(root).passed:
            message = "six_category_reconciliation_failed"
            raise EvidenceInputError(message)
        manifest = _manifest(root)
        predicate = EvidencePredicate(
            release=_identity(manifest),
            frozen_at=request.frozen_at,
            parent_sha256=request.parent_sha256,
            approved_public_urls=tuple(sorted(set(request.approved_public_urls))),
            review_evidence=request.review_evidence,
            publication_evidence=request.publication_evidence,
        )
        private_pem, key_stat = read_signing_key(key)
        stage_inputs(request, side, key_stat)
        views = _project(root, side, manifest, predicate)
        write_document(side / INDEX, canonical_document(views.index))
        write_document(side / DRAFT, canonical_document(views.draft))
        envelope = sign_evidence(predicate, _subjects(root, side), private_pem)
        write_document(side / ENVELOPE, envelope)
    return views


def _verify_snapshot(
    request: VerifyEvidence, manifest: DeliveryManifest, root: Path, side: Path, trust: bytes
) -> TrustReceipt:
    actual = _identity(manifest)
    expected = ReleaseIdentity(
        release_id=request.expected_release,
        dataset_id=request.expected_dataset
        if request.expected_dataset is not None
        else actual.dataset_id,
        version_id=request.expected_version
        if request.expected_version is not None
        else actual.version_id,
    )
    return verify_evidence(
        read_document(side / ENVELOPE),
        trust,
        expected,
        actual,
        _subjects(root, side),
    )


def _reason(error: BaseException) -> str:
    if isinstance(error, (ValidationError, AttestationError)):
        return str(error)
    return f"invalid_evidence_input ({type(error).__name__})"


def verify_package(request: VerifyEvidence) -> AttestedReport:
    """Recompute all subject digests and both signed views from safe snapshots."""
    trust_path = separate_locations(request.package, request.sidecar, request.trust)
    trust = read_document(trust_path, resolved=True)
    with package_snapshot(request.package) as root:
        report = reconcile(root)
        receipt: TrustReceipt | None = None
        try:
            with package_snapshot(
                request.sidecar, limits=_SIDE_LIMITS, directory_only=True
            ) as side:
                inventory(side)
                manifest = _manifest(root)
                receipt = _verify_snapshot(request, manifest, root, side, trust)
                views = _project(root, side, manifest, receipt.predicate)
                if read_document(side / INDEX) != canonical_document(views.index) or read_document(
                    side / DRAFT
                ) != canonical_document(views.draft):
                    message = "signed_documents_disagree_with_evidence_projection"
                    raise EvidenceInputError(message)
                return AttestedReport(
                    passed=report.passed,
                    reconciliation=report,
                    attestation=receipt,
                    draft_status=views.draft.status,
                )
        except _FAILURES as error:
            if isinstance(error, AuthenticatedMismatchError):
                receipt = error.receipt
            return AttestedReport(
                passed=False, reconciliation=report, attestation=receipt, error=_reason(error)
            )


def _attachment(value: str) -> AttachmentInput:
    name, separator, location = value.partition("=")
    if separator and location:
        try:
            return AttachmentInput(name=name, path=Path(location))
        except ValueError:
            pass
    message = "expected a logical name and a local file (NAME=PATH)"
    raise argparse.ArgumentTypeError(message)


def main(argv: list[str] | None = None) -> None:
    """Create a sidecar using an explicitly supplied key and frozen UTC instant."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--output", required=True, type=Path, dest="sidecar")
    parser.add_argument("--private-key", required=True, type=Path)
    parser.add_argument("--frozen-at", required=True, help="ISO 8601 instant with a timezone")
    parser.add_argument("--parent-sha256")
    for name in ("datasheet", "croissant", "declaration"):
        parser.add_argument(f"--{name}", type=Path)
    parser.add_argument("--attachment", dest="attachments", action="append", type=_attachment)
    parser.add_argument("--allow-public-url", dest="approved_public_urls", action="append")
    parser.add_argument("--review-evidence", help="logical attachment name")
    parser.add_argument("--publication-evidence", help="logical attachment name")
    args = vars(parser.parse_args(argv))
    try:
        request = CreateEvidence.model_validate({k: v for k, v in args.items() if v is not None})
        views = create_evidence(request)
    except _FAILURES as error:
        Console(stderr=True).print(_reason(error), markup=False, highlight=False)
        raise SystemExit(2) from None
    Console().print(views.draft.status, markup=False)


def verify_command(args: argparse.Namespace) -> None:
    """Serve the explicit attested branch of the recipient command."""
    console = Console()
    try:
        if args.manifest != Path("MANIFEST.json"):
            message = "attested_mode_requires_packaged_manifest"
            raise EvidenceInputError(message)
        if args.attestation is None or args.trust is None or not args.expect_release:
            message = "attested_mode_requires_attestation_trust_and_expect_release"
            raise EvidenceInputError(message)
        request = VerifyEvidence(
            package=args.source,
            sidecar=args.attestation,
            trust=args.trust,
            expected_release=args.expect_release,
            expected_dataset=args.expect_dataset,
            expected_version=args.expect_version,
        )
        report = verify_package(request)
    except _FAILURES as error:
        message = json.dumps({"error": "invalid_attestation", "reason": _reason(error)})
        console.print(message, markup=False, highlight=False, soft_wrap=True)
        raise SystemExit(2) from None
    if args.json_output:
        console.print(report.model_dump_json(), markup=False, highlight=False, soft_wrap=True)
    else:
        for category in report.reconciliation.categories:
            console.print(f"{category.name}: {'PASS' if category.passed else 'FAIL'}")
        if report.attestation:
            receipt = report.attestation
            console.print(
                f"Signature: PASS (Ed25519)\nTrusted publisher: {receipt.publisher}\n"
                f"Trust policy: {receipt.policy_version} "
                f"[{receipt.valid_from}, {receipt.valid_until})"
                f"\nRevocation: {receipt.revocation}\n"
                f"Release binding: {'PASS' if receipt.identity_verified else 'FAIL'}\n"
                f"Public sources: {'PASS' if receipt.disclosure_policy_verified else 'FAIL'}\n"
                f"Signed subjects: {'PASS' if receipt.subjects_verified else 'FAIL'}",
                markup=False,
            )
        console.print(report.error or str(report.draft_status), markup=False)
    if not report.passed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
