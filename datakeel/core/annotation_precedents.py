# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Read-only references from current annotation suspicions to observed rework."""

from typing import Literal

from pydantic import Field

from datakeel.core.annotation_models import AnnotationBatch, FindingCode
from datakeel.core.annotation_sampling import AnnotationQualityOverview
from datakeel.core.models import BoundaryModel

AnnotationField = Literal["labels", "boxes", "polygons", "spans"]
InspectionStatus = Literal["defective", "not_defective", "conflicting", "not_inspected"]
PrecedentStatus = Literal[
    "no_version", "no_batch", "ambiguous", "no_findings", "no_match", "matched"
]


class AnnotationPrecedentsParams(BoundaryModel):
    """Find earlier repairs for suspicions on the latest batch of one dataset version."""

    dataset_id: str = Field(min_length=1)
    version_id: str | None = Field(default=None, min_length=1)
    code: FindingCode | None = None
    limit: int = Field(default=3, ge=1, le=5, strict=True)


class InspectionCounts(BoundaryModel):
    """Count distinct prior batch/sample pairs for the same rule and annotation field."""

    defective: int = Field(ge=0)
    not_defective: int = Field(ge=0)
    conflicting: int = Field(ge=0)
    not_inspected: int = Field(ge=0)


class AnnotationPrecedent(BoundaryModel):
    """Link a current finding to a changed record on a different sample.

    The rule disappeared after the edit. Inspection decisions apply to the
    previous sample as a whole. They do not establish which object was wrong.
    """

    code: FindingCode
    sample_id: str
    finding_id: str
    previous_batch_id: str
    previous_sample_id: str
    previous_finding_id: str
    reworked_batch_id: str
    timing: Literal["same_rework", "prior_rework"]
    match_basis: Literal["same_rule_changed_annotation"] = "same_rule_changed_annotation"
    changed_fields: tuple[AnnotationField, ...] = Field(min_length=1)
    inspection_scope: Literal["previous_sample_only"] = "previous_sample_only"
    inspection_status: InspectionStatus
    inspection_ids: tuple[str, ...] = Field(max_length=2)
    inspection_counts: InspectionCounts
    advice: str
    advice_zh: str


class AnnotationPrecedents(BoundaryModel):
    """Bound the number of displayed findings while retaining contrary sample evidence."""

    dataset_id: str
    version_id: str | None
    batch_id: str | None = None
    status: PrecedentStatus
    finding_count: int = Field(default=0, ge=0)
    match_count: int = Field(default=0, ge=0)
    matches: tuple[AnnotationPrecedent, ...] = Field(default=(), max_length=5)
    counterexample_codes: tuple[FindingCode, ...] = ()
    conflicting_codes: tuple[FindingCode, ...] = ()
    truncated: bool = False
    history_truncated: bool = False
    automatic_application: Literal[False] = False


class ReviewWindow(BoundaryModel):
    """Bind the review history to digest-checked inputs without exposing storage rows."""

    overview: AnnotationQualityOverview
    inputs: dict[str, AnnotationBatch]
    truncated: bool

    def source_files(self) -> tuple[str, ...]:
        """Retain the supporting identities even when results are limited to one example."""
        files = {
            sample
            for batch in self.overview.batches
            for finding in batch.result.findings
            for sample in (finding.sample_id, *finding.related_sample_ids)
        }
        return tuple(sorted(files))
