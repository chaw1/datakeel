# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Bounded evidence from independent reviews of earlier drafts in a production project."""

from typing import Literal

from pydantic import Field

from datakeel.core.models import AssetRef, BoundaryModel
from datakeel.core.production_models import AnnotationRevision, ProductionTask, Review
from datakeel.core.production_reads import ProjectReadParams

type PrecedentKind = Literal["box", "polygon", "span", "label"]
type PrecedentChange = Literal["increased", "decreased", "geometry", "attributes", "unchanged"]
type PrecedentStatus = Literal[
    "no_model_draft", "unsupported", "no_match", "unchanged_only", "matched", "conflicting"
]


class ProductionPrecedentsParams(ProjectReadParams):
    """Select one editable task and cap the number of examples shown."""

    task_id: str = Field(min_length=1)
    limit: int = Field(default=3, ge=1, le=5, strict=True)


class ProductionPrecedent(BoundaryModel):
    """Describe an observed change for one shared category without copying the annotation."""

    task_id: str
    file_id: str
    model_revision_id: str
    human_revision_id: str
    review_id: str
    kind: PrecedentKind
    category: str
    change: PrecedentChange
    before_count: int
    after_count: int


class ProductionPrecedents(BoundaryModel):
    """Report comparable tasks and opposing count changes observed at read time.

    Reviews may postdate the current draft, so this cannot measure prediction improvement.
    """

    project_id: str
    dataset_id: str
    version_id: str
    task_id: str
    file_id: str
    revision_id: str | None
    status: PrecedentStatus
    changed_tasks: int = 0
    unchanged_tasks: int = 0
    conflicting: bool = False
    examples: tuple[ProductionPrecedent, ...] = ()
    truncated: bool = False
    automatic_application: Literal[False] = False


class PrecedentRead(BoundaryModel):
    """Keep all authorization references even when only a few examples are displayed."""

    result: ProductionPrecedents
    asset_refs: tuple[AssetRef, ...]


class PrecedentHistory(BoundaryModel):
    """Read one project snapshot, marking which revisions already use display coordinates."""

    tasks: tuple[ProductionTask, ...]
    revisions: tuple[tuple[AnnotationRevision, bool], ...]
    approvals: tuple[Review, ...]
    holders: tuple[tuple[str, str], ...]


def preceding_model(
    revisions: dict[str, AnnotationRevision], approved: AnnotationRevision
) -> AnnotationRevision | None:
    """Walk the immutable parent chain without guessing order from timestamps."""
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
