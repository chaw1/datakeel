# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Small, versioned read contracts for a local dataset handoff."""

from typing import Literal

from datakeel.core.models import BoundaryModel

EvidenceGap = Literal[
    "no_version",
    "no_files",
    "missing_hashes",
    "missing_datasheet",
    "unpublished_datasheet",
    "no_annotation_batch",
    "inspection_missing",
    "inspection_rejected",
    "ambiguous_review",
    "unassessed_findings",
]


class QualityFacts(BoundaryModel):
    """Separate recorded hash coverage from repeated content and overall scoring."""

    score: float | None
    grade: str | None
    database_rule_score: float | None
    incomplete_files: int
    missing_hashes: int
    repeated_hashes: int
    issue_count: int
    critical_count: int


class ReworkFacts(BoundaryModel):
    """Describe changes in suspected findings without claiming a successful inspection."""

    previous_batch_id: str
    corrected: int
    introduced: int
    remaining: int
    unassessed: int


class ReviewFacts(BoundaryModel):
    """Report only the latest batch on the scored version and its own inspection."""

    status: Literal["no_batch", "not_inspected", "accepted", "rejected", "ambiguous"]
    batch_id: str | None = None
    suspected_findings: int | None = None
    inspection_id: str | None = None
    inspected: int | None = None
    defective: int | None = None
    rework: ReworkFacts | None = None


class DocumentationFacts(BoundaryModel):
    """Reference the selected exact-version publication or draft, without its prose."""

    status: Literal["missing", "draft", "published"]
    document_id: str | None = None


class ContextEvidence(BoundaryModel):
    """Expose measured evidence and unknowns separately from tool discovery."""

    schema_version: Literal["dataset-context/v1"] = "dataset-context/v1"
    dataset_id: str
    dataset_name: str
    version_id: str | None
    file_count: int
    modalities: dict[str, int]
    quality: QualityFacts
    review: ReviewFacts
    documentation: DocumentationFacts
    gaps: tuple[EvidenceGap, ...]
    delivery: Literal["not_evaluated"] = "not_evaluated"


class DatasetContext(ContextEvidence):
    """Attach profile-specific read suggestions without including them in the evidence digest."""

    next_reads: tuple[str, ...]
    evidence_digest: str
