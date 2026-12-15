# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Validate imported work and compare it only with explicitly inspected units."""

from collections.abc import Iterable

from datakeel.annotation_qa.rework import changed_samples, compare_rework
from datakeel.core.annotation_models import AnnotationBatch, ReworkComparison
from datakeel.core.annotation_sampling import SamplingInspection
from datakeel.core.errors import ValidationError
from datakeel.core.models import FileItem
from datakeel.core.production_segments import validate_segment_media

MAX_BATCH_SAMPLES = 10000
MAX_BATCH_ANNOTATIONS = 100000


def validate_batch(manifest: Iterable[FileItem], batch: AnnotationBatch) -> None:
    """Validate membership and time intervals against the same immutable manifest."""
    samples = {item.sample_id for item in batch.annotations}
    files = {item.id: item for item in manifest}
    if (
        not samples
        or len(samples) > MAX_BATCH_SAMPLES
        or len(batch.annotations) > MAX_BATCH_ANNOTATIONS
    ):
        message = "Annotation batches require 1 to 10000 samples and at most 100000 annotations"
        raise ValidationError(message)
    if not samples <= files.keys():
        message = "Annotation samples must belong to the selected immutable version"
        raise ValidationError(message)
    if any(
        pair.sample_id not in samples or pair.other_sample_id not in samples
        for pair in batch.near_duplicates
    ):
        message = "Near-duplicate endpoints must belong to this annotation batch"
        raise ValidationError(message)
    for record in batch.annotations:
        if record.segments is not None:
            validate_segment_media(files[record.sample_id], record)


def compare_inspected(
    before: AnnotationBatch, after: AnnotationBatch, inspections: Iterable[SamplingInspection]
) -> ReworkComparison:
    """Keep sample-level inspection counts separate from automated rule findings."""
    comparison = compare_rework(before, after)
    defects = {
        check.sample_id
        for inspection in inspections
        for check in inspection.checks
        if check.defective
    }
    return comparison.model_copy(
        update={
            "inspection_defects": len(defects),
            "inspection_defects_changed": len(defects & changed_samples(before, after)),
        }
    )
