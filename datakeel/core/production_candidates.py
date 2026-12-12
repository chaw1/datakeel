# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Bind a bounded, read-only tile experiment to the immutable draft that produced it."""

from typing import Self

from pydantic import ConfigDict

from datakeel.core.errors import ConflictError
from datakeel.core.models import BoundaryModel
from datakeel.core.prelabel_replay_models import CandidatePoolEvidence
from datakeel.core.prelabel_tiling_models import SelectionPolicy
from datakeel.core.production_models import AnnotationRevision


class CandidatePolicyChanges(SelectionPolicy):
    """Only explicitly supplied fields replace the recorded policy, including explicit null."""

    model_config = ConfigDict(strict=True)

    def apply_to(self, original: SelectionPolicy) -> SelectionPolicy:
        """Resolve a partial policy against this revision, not today's model defaults."""
        return SelectionPolicy.model_validate(
            original.model_dump() | self.model_dump(exclude_unset=True), strict=True
        )


class RevisionCandidates(BoundaryModel):
    """Keep provenance with exported proposals, separately from public revision history."""

    task_id: str
    revision_id: str
    sample_id: str
    model_name: str
    model_version: str
    pool: CandidatePoolEvidence

    @classmethod
    def bind(cls, revision: AnnotationRevision, pool: CandidatePoolEvidence) -> Self:
        """Require the original upright image, model provenance and selected boxes to agree."""
        record = revision.annotation
        tile = pool.tiles[0]
        by_id = {candidate.candidate_id: candidate for candidate in pool.candidates}
        selected = [by_id[key] for key in pool.kept_ids]
        boxes = [(box.category, (box.x1, box.y1, box.x2, box.y2)) for box in record.boxes or ()]
        if (
            revision.source != "model"
            or not revision.model_name
            or not revision.model_version
            or revision.candidate_pool_status != "available"
            or (record.image_width, record.image_height) != (tile.full_width, tile.full_height)
            or [(item.label, item.box) for item in selected] != boxes
        ):
            message = "Saved candidates do not match the model revision"
            raise ConflictError(message)
        return cls(
            task_id=revision.task_id,
            revision_id=revision.id,
            sample_id=record.sample_id,
            model_name=revision.model_name,
            model_version=revision.model_version,
            pool=pool,
        )
