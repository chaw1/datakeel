# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Select review evidence without reading source objects or treating an edit as a rule."""

from __future__ import annotations

import json
from collections import defaultdict
from typing import TYPE_CHECKING, NamedTuple

from datakeel.core.annotation_models import AnnotationPolygon
from datakeel.core.errors import NotFoundError
from datakeel.core.models import AssetRef
from datakeel.core.production_precedents import (
    PrecedentRead,
    ProductionPrecedent,
    ProductionPrecedents,
    preceding_model,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from datakeel.core.annotation_models import AnnotationRecord
    from datakeel.core.production_models import AnnotationRevision, ProductionTask, Project, Review
    from datakeel.core.production_precedents import (
        PrecedentChange,
        PrecedentHistory,
        PrecedentKind,
        PrecedentStatus,
        ProductionPrecedentsParams,
    )

_MAX_CATEGORY = 128

type Category = tuple[PrecedentKind, str]
type Objects = dict[Category, list[tuple[str, str]]]


class _Evidence(NamedTuple):
    model: AnnotationRevision
    human: AnnotationRevision
    review: Review


class _Index:
    """Index histories once, including former annotation holders and pass-through actors."""

    def __init__(self, history: PrecedentHistory) -> None:
        self.revisions = {row.id: row for row, _ in history.revisions}
        self.display = {row.id for row, displayed in history.revisions if displayed}
        self.approvals = {
            (row.task_id, row.revision_id, row.round): row
            for row in history.approvals
            if row.decision == "approve"
        }
        self.authors = set(history.holders)
        for row in self.revisions.values():
            if row.source == "human" or row.pass_through:
                self.authors.add((row.task_id, row.actor))
            if row.pass_through:
                self.authors.add((row.task_id, row.pass_through.triggered_by))

    def reference(self, task: ProductionTask, draft: AnnotationRevision) -> _Evidence | None:
        """Require an independent approval of this exact current head in this round."""
        head = self.revisions.get(task.approved_revision_id or "")
        if (
            not head
            or head.source != "human"
            or head.task_id != task.id
            or head.id != task.latest_revision_id
            or head.annotation.sample_id != task.sample_id
            or head.id not in self.display
        ):
            return None
        review = self.approvals.get((task.id, head.id, task.round))
        if (
            not review
            or review.actor == task.annotator_id
            or (task.id, review.actor) in self.authors
        ):
            return None
        model = preceding_model(self.revisions, head)
        if (
            model is None
            or model.id not in self.display
            or model.model_name != draft.model_name
            or model.model_version != draft.model_version
            or model.annotation.sample_id != task.sample_id
        ):
            return None
        return _Evidence(model, head, review)


def _polygon_geometry(polygon: AnnotationPolygon) -> str:
    """Start at the smallest distinct vertex and follow the smaller of its two neighbors.

    Saved polygons have at least three distinct vertices. This gives both traversal
    directions the same representation while preserving which vertices share an edge.
    """
    points = [(p.x or 0.0, p.y or 0.0) for p in polygon.points]
    start = points.index(min(points))
    ring = points[start:] + points[:start]
    if ring[-1] < ring[1]:
        ring[1:] = reversed(ring[1:])
    return json.dumps(ring)


def _objects(record: AnnotationRecord) -> Objects:
    """Keep attribute values and exact recorded geometry private, ignoring object order."""
    groups: Objects = defaultdict(list)
    for label in set(record.labels or ()):
        groups["label", label].append(("", json.dumps(record.attributes, sort_keys=True)))
    fields: tuple[PrecedentKind, ...] = ("box", "polygon", "span")
    for kind, items in zip(fields, (record.boxes, record.polygons, record.spans), strict=True):
        for item in items or ():
            geometry = (
                _polygon_geometry(item)
                if isinstance(item, AnnotationPolygon)
                else item.model_dump_json(exclude={"attributes", "category"})
            )
            attributes = json.dumps(item.attributes, sort_keys=True)
            groups[kind, item.category].append((geometry, attributes))
    for group in groups.values():
        group.sort()
    return groups


def _change(before: list[tuple[str, str]], after: list[tuple[str, str]]) -> PrecedentChange:
    if len(before) != len(after):
        return "increased" if len(after) > len(before) else "decreased"
    if [geometry for geometry, _ in before] != [geometry for geometry, _ in after]:
        return "geometry"
    return "unchanged" if before == after else "attributes"


def _examples(reference: _Evidence, categories: set[Category]) -> Iterator[ProductionPrecedent]:
    model, human, review = reference
    original, record = model.annotation, human.annotation
    recorded = {
        "box": original.boxes is not None and record.boxes is not None,
        "polygon": original.polygons is not None and record.polygons is not None,
        "span": original.spans is not None and record.spans is not None,
        "label": original.labels is not None and record.labels is not None,
    }
    before, after = _objects(original), _objects(record)
    for key in sorted(categories.intersection(before.keys() | after.keys())):
        kind, category = key
        if not recorded[kind]:
            continue
        previous, current = before.get(key, []), after.get(key, [])
        yield ProductionPrecedent(
            task_id=model.task_id,
            file_id=record.sample_id,
            model_revision_id=model.id,
            human_revision_id=human.id,
            review_id=review.id,
            kind=kind,
            category=category,
            change=_change(previous, current),
            before_count=len(previous),
            after_count=len(current),
        )


def _prioritize(
    items: list[ProductionPrecedent],
) -> tuple[list[ProductionPrecedent], bool]:
    """Prefer a changed example, its opposing direction and then an unchanged control."""
    increased = {(x.kind, x.category) for x in items if x.change == "increased"}
    decreased = {(x.kind, x.category) for x in items if x.change == "decreased"}
    conflict = increased & decreased
    picked: dict[str, ProductionPrecedent] = {}
    if conflict:
        first = next(
            x
            for x in items
            if x.change in {"increased", "decreased"} and (x.kind, x.category) in conflict
        )
        opposite = next(
            x
            for x in items
            if (x.kind, x.category) == (first.kind, first.category)
            and x.change == ("increased" if first.change == "decreased" else "decreased")
        )
        picked[first.task_id], picked[opposite.task_id] = first, opposite
    for item in items:
        if item.change != "unchanged":
            picked.setdefault(item.task_id, item)
    changed = len(picked)
    for item in items:
        picked.setdefault(item.task_id, item)
    ranked = list(picked.values())
    if changed and changed < len(ranked):
        ranked.insert(2 if conflict else 1, ranked.pop(changed))
    return ranked, bool(conflict)


def _matches(
    history: PrecedentHistory, index: _Index, draft: AnnotationRevision, categories: set[Category]
) -> list[ProductionPrecedent]:
    references = [
        reference
        for task in history.tasks
        if task.state in {"approved", "finalized"}
        and task.sample_id != draft.annotation.sample_id
        and task.id != draft.task_id
        and (reference := index.reference(task, draft)) is not None
    ]
    references.sort(key=lambda ref: (ref.review.created_at, ref.review.id), reverse=True)
    return [item for ref in references for item in _examples(ref, categories)]


def _refs(result: ProductionPrecedents, ranked: list[ProductionPrecedent]) -> Iterator[AssetRef]:
    version = result.version_id
    yield AssetRef(asset_type="project", asset_id=result.project_id)
    yield AssetRef(asset_id=result.dataset_id, version=version)
    yield AssetRef(asset_type="version", asset_id=version, version=version)
    yield AssetRef(asset_type="production_task", asset_id=result.task_id)
    yield AssetRef(asset_type="file", asset_id=result.file_id, version=version)
    if result.revision_id:
        yield AssetRef(asset_type="annotation_revision", asset_id=result.revision_id)
    for item in ranked:
        yield AssetRef(asset_type="production_task", asset_id=item.task_id)
        yield AssetRef(asset_type="file", asset_id=item.file_id, version=version)
        yield AssetRef(asset_type="annotation_revision", asset_id=item.model_revision_id)
        yield AssetRef(asset_type="annotation_revision", asset_id=item.human_revision_id)
        yield AssetRef(asset_type="review", asset_id=item.review_id)


def find_precedents(
    project: Project, query: ProductionPrecedentsParams, history: PrecedentHistory
) -> PrecedentRead:
    """Compare only the current editable model draft with independent same-project decisions."""
    target = next((task for task in history.tasks if task.id == query.task_id), None)
    if target is None or target.project_id != project.id or project.id != query.project_id:
        message = "Task not found in the selected project"
        raise NotFoundError(message)
    index = _Index(history)
    draft = index.revisions.get(target.latest_revision_id or "")
    status: PrecedentStatus = "no_model_draft"
    revision_id = None
    ranked: list[ProductionPrecedent] = []
    conflicting = False
    changed = 0
    if (
        draft
        and draft.source == "model"
        and draft.task_id == target.id
        and draft.annotation.sample_id == target.sample_id
        and target.state in {"pending", "in_progress"}
    ):
        revision_id = draft.id
        status = "unsupported"
        categories = {
            key for key in _objects(draft.annotation) if key[1] and len(key[1]) <= _MAX_CATEGORY
        }
        if draft.id in index.display and draft.model_name and draft.model_version and categories:
            ranked, conflicting = _prioritize(_matches(history, index, draft, categories))
            changed = sum(item.change != "unchanged" for item in ranked)
            status = (
                "conflicting"
                if conflicting
                else "matched"
                if changed
                else "unchanged_only"
                if ranked
                else "no_match"
            )
    result = ProductionPrecedents(
        project_id=project.id,
        dataset_id=project.dataset_id,
        version_id=project.version_id,
        task_id=target.id,
        file_id=target.sample_id,
        revision_id=revision_id,
        status=status,
        changed_tasks=changed,
        unchanged_tasks=len(ranked) - changed,
        conflicting=conflicting,
        examples=tuple(ranked[: query.limit]),
        truncated=len(ranked) > query.limit,
    )
    return PrecedentRead(result=result, asset_refs=tuple(_refs(result, ranked)))
