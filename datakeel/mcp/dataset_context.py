# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Build a compact, authorized handoff from a single governance snapshot."""

from collections import Counter

from pydantic import TypeAdapter

from datakeel.actions.policy import digest
from datakeel.core.annotation_sampling import AnnotationQualityOverview, AnnotationQualityReport
from datakeel.core.data_asset_models import AccessContext
from datakeel.core.errors import AuthorizationError
from datakeel.core.models import AssetRef
from datakeel.mcp.context_models import (
    ContextEvidence,
    DatasetContext,
    DocumentationFacts,
    EvidenceGap,
    QualityFacts,
    ReviewFacts,
    ReworkFacts,
)
from datakeel.mcp.options import GatewayOptions
from datakeel.ontology.tool_refs import extract_refs, unique_refs
from datakeel.quality.models import DatasheetReference, GovernanceRead, QualityView
from datakeel.storage.data_asset_access import require_access
from datakeel.storage.database import Database
from datakeel.storage.governance_service import read_governance

_FORMAT_COUNTS = TypeAdapter(dict[str, dict[str, int]])
_COUNT = TypeAdapter(int)
_MODALITIES = frozenset(
    {"image", "audio", "video", "text", "pointcloud", "tabular", "table", "document", "unknown"}
)
_REVIEW_GAPS: dict[str, EvidenceGap] = {
    "no_batch": "no_annotation_batch",
    "not_inspected": "inspection_missing",
    "rejected": "inspection_rejected",
    "ambiguous": "ambiguous_review",
}
_NAME_LIMIT = 120


def _rework(report: AnnotationQualityReport) -> ReworkFacts | None:
    change = report.comparison
    if change is None or not report.rework_of:
        return None
    return ReworkFacts(
        previous_batch_id=report.rework_of,
        corrected=change.corrected_count,
        introduced=change.introduced_count,
        remaining=change.remaining_count,
        unassessed=change.unassessed_count,
    )


def review_facts(overview: AnnotationQualityOverview | None) -> ReviewFacts:
    """Bind a verdict to the latest batch only. Ties do not establish chronology."""
    if overview is None or overview.latest is None:
        return ReviewFacts(status="no_batch")
    report = overview.latest
    if (
        report.dataset_id != overview.dataset_id
        or report.version_id != overview.version_id
        or any(b.id != report.id and b.created_at >= report.created_at for b in overview.batches)
    ):
        return ReviewFacts(status="ambiguous")
    inspections = [
        item
        for item in overview.inspections
        if item.batch_id == report.id
        and item.dataset_id == report.dataset_id
        and item.version_id == report.version_id
    ]
    latest = max(inspections, key=lambda item: item.created_at, default=None)
    if latest is None or sum(item.created_at == latest.created_at for item in inspections) > 1:
        return ReviewFacts(
            status="not_inspected" if latest is None else "ambiguous",
            batch_id=report.id,
            suspected_findings=len(report.result.findings),
            rework=_rework(report),
        )
    return ReviewFacts(
        status="accepted" if latest.accepted else "rejected",
        batch_id=report.id,
        suspected_findings=len(report.result.findings),
        rework=_rework(report),
        inspection_id=latest.id,
        inspected=len(latest.checks),
        defective=latest.defective_count,
    )


def _quality(view: QualityView) -> QualityFacts:
    passed = observed = unique = 0
    if view.file_count:
        completeness = view.dimensions["completeness"].details
        hashes = view.dimensions["uniqueness"].details
        passed = _COUNT.validate_python(completeness["passed"], strict=True)
        observed = _COUNT.validate_python(hashes["hashes_observed"], strict=True)
        unique = _COUNT.validate_python(hashes["unique_hashes"], strict=True)
    rule_score = view.rules.score if view.rules else None
    measured = view.file_count > 0 or rule_score is not None
    return QualityFacts(
        score=view.total if measured else None,
        grade=view.grade if measured else None,
        database_rule_score=rule_score,
        incomplete_files=view.file_count - passed,
        missing_hashes=view.file_count - observed,
        repeated_hashes=observed - unique,
        issue_count=len(view.issues),
        critical_count=sum(issue.severity == "critical" for issue in view.issues),
    )


def _modalities(view: QualityView) -> dict[str, int]:
    if not view.file_count:
        return {}
    groups = _FORMAT_COUNTS.validate_python(view.dimensions["consistency"].details["groups"])
    counts: Counter[str] = Counter()
    for modality, formats in groups.items():
        counts[modality if modality in _MODALITIES else "other"] += sum(formats.values())
    return dict(sorted(counts.items()))


def _documentation(document: DatasheetReference | None) -> DocumentationFacts:
    if document is None:
        return DocumentationFacts(status="missing")
    return DocumentationFacts(
        status="published" if document.published else "draft", document_id=document.id
    )


def _gaps(
    version_id: str | None,
    file_count: int,
    quality: QualityFacts,
    review: ReviewFacts,
    doc: DocumentationFacts,
) -> tuple[EvidenceGap, ...]:
    gaps: list[EvidenceGap] = []
    if version_id is None:
        gaps.append("no_version")
    if file_count == 0:
        gaps.append("no_files")
    if quality.missing_hashes:
        gaps.append("missing_hashes")
    if doc.status != "published":
        gaps.append("missing_datasheet" if doc.status == "missing" else "unpublished_datasheet")
    if gap := _REVIEW_GAPS.get(review.status):
        gaps.append(gap)
    if review.rework and review.rework.unassessed:
        gaps.append("unassessed_findings")
    return tuple(gaps)


def _evidence(dataset_id: str, source: GovernanceRead) -> ContextEvidence:
    view = QualityView.model_validate(source.data)
    quality = _quality(view)
    doc = _documentation(source.document)
    review = review_facts(source.annotation)
    name = source.dataset_name
    return ContextEvidence(
        dataset_id=dataset_id,
        dataset_name=name if len(name) <= _NAME_LIMIT else name[: _NAME_LIMIT - 1] + "…",
        version_id=source.version_id,
        file_count=view.file_count,
        modalities=_modalities(view),
        quality=quality,
        review=review,
        documentation=doc,
        gaps=_gaps(source.version_id, view.file_count, quality, review, doc),
    )


def dataset_context(db: Database, dataset_id: str, options: GatewayOptions) -> DatasetContext:
    """Recheck source grants on every read, including the exact scored version."""
    if options.dataset_id is not None and dataset_id != options.dataset_id:
        msg = "Resource is outside the gateway dataset scope"
        raise AuthorizationError(msg)
    access = AccessContext(actor="local", entry="mcp", scope="query")
    dataset = AssetRef(asset_id=dataset_id)
    require_access(db, (dataset,), access, record=False)
    source = read_governance(db, dataset_id, access=access, include_document=True)
    refs = [dataset, *source.asset_refs, *extract_refs(source.data.model_dump(mode="json"))]
    if version := source.version_id:
        refs.extend(
            (
                AssetRef(asset_id=dataset_id, version=version),
                AssetRef(asset_type="version", asset_id=version, version=version),
            )
        )
    evidence = _evidence(dataset_id, source)
    require_access(db, tuple(unique_refs(refs)), access)
    reads = ["get_quality"]
    if version and evidence.review.status != "no_batch":
        reads.insert(0, "annotation_quality")
        if evidence.review.suspected_findings:
            reads.insert(1, "annotation_precedents")
    if evidence.file_count:
        reads.append("search_files")
    return DatasetContext(
        **evidence.model_dump(),
        next_reads=tuple(name for name in reads if options.allows(name)),
        evidence_digest=digest(evidence.model_dump(mode="json")),
    )
