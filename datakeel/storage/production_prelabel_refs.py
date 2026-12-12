# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Pair each approved human revision with its closest preceding model draft.

These pairs are the only reference set for prelabel accuracy and for calibrating confidence
tiers: unreviewed work and approved model-only revisions never count as human references.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from datakeel.annotation_qa import compare_records, record_objects
from datakeel.core.production_catalog_models import ParsedPrediction
from datakeel.core.production_models import AnnotationRevision
from datakeel.storage.annotation_frames import revision_view
from datakeel.storage.production_rows import ProductionRevisionRow, ProductionTaskRow


def _preceding_model(
    revisions: dict[str, AnnotationRevision], approved: AnnotationRevision
) -> AnnotationRevision | None:
    identifier = approved.previous_revision_id
    seen: set[str] = set()
    while identifier is not None and identifier not in seen:
        seen.add(identifier)
        revision = revisions.get(identifier)
        if revision is None or revision.task_id != approved.task_id:
            return None
        if revision.source == "model":
            return revision
        identifier = revision.previous_revision_id
    return None


def approved_references(
    session: Session, project_id: str
) -> list[tuple[AnnotationRevision, AnnotationRevision]]:
    """Return (model draft, approved human head) pairs in task identity order.

    Both sides are read upright: legacy stored-frame rows are converted on read.
    """
    task = ProductionTaskRow
    statement = (
        select(ProductionRevisionRow, task.approved_revision_id)
        .join(task)
        .where(
            ProductionRevisionRow.project_id == project_id,
            task.project_id == project_id,
            task.state.in_(("approved", "finalized")),
            task.approved_revision_id.is_not(None),
        )
        .order_by(task.id)
    )
    revisions: dict[str, AnnotationRevision] = {}
    heads: list[AnnotationRevision] = []
    for row, approved_id in session.execute(statement):
        revision = revision_view(session, row)
        revisions[row.id] = revision
        if row.id == approved_id and revision.source == "human":
            heads.append(revision)
    return [(model, head) for head in heads if (model := _preceding_model(revisions, head))]


def object_confidences(revision: AnnotationRevision | ParsedPrediction) -> tuple[float, ...]:
    """Per-object confidence in canonical order; older drafts repeat the revision value."""
    count = len(record_objects(revision.annotation))
    if len(revision.object_confidences) == count:
        return revision.object_confidences
    return (revision.confidence if revision.confidence is not None else 0.0,) * count


def confidence_observations(
    references: list[tuple[AnnotationRevision, AnnotationRevision]],
) -> list[tuple[float, bool]]:
    """List (confidence, IoU >= 0.5 hit) for every model object with a human reference."""
    result: list[tuple[float, bool]] = []
    for model, human in references:
        hits = compare_records(model.annotation, human.annotation).model_hits()
        result.extend(zip(object_confidences(model), hits, strict=True))
    return result
