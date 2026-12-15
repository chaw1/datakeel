# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Compare real saved revisions, assignment history and independently approved heads."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError
from sqlalchemy import event

from datakeel.actions.production_parameters import (
    AssignTasksParams,
    ConfigureProjectParams,
    ReopenTaskParams,
    ReviewTaskParams,
    SaveRevisionParams,
    SubmitTaskParams,
)
from datakeel.core.annotation_models import (
    AnnotationBox,
    AnnotationPoint,
    AnnotationPolygon,
    AnnotationRecord,
)
from datakeel.core.errors import AuthorizationError, NotFoundError
from datakeel.core.models import AssetRef, JsonDocument, new_id, utcnow
from datakeel.core.production_catalog_models import LabelSet, ProductionLabel
from datakeel.core.production_precedents import ProductionPrecedents, ProductionPrecedentsParams
from datakeel.ontology.functions import invoke_function
from datakeel.storage.production_assignments import assign_tasks
from datakeel.storage.production_projects import configure_project
from datakeel.storage.production_queries import (
    get_task,
    list_reviews,
    list_revisions,
    production_precedents,
)
from datakeel.storage.production_reviews import reopen_task, review_task, submit_task
from datakeel.storage.production_revisions import append_revision
from datakeel.storage.production_tasks import require_task
from tests.assets.entry_helpers import grant, publish, revoke
from tests.production_helpers import production_fixture

if TYPE_CHECKING:
    from datakeel.core.production_models import ProductionTask
    from datakeel.ontology.models import FunctionResult
    from datakeel.storage.database import Database

_PRIVATE = "private reviewer text"


def box_record(task: ProductionTask, count: int = 1, *, left: float = 1) -> AnnotationRecord:
    """Build a generated annotation with a chosen box count and horizontal offset."""
    return AnnotationRecord(
        sample_id=task.sample_id,
        annotator_id="source-model",
        boxes=tuple(
            AnnotationBox(category="cat", x1=left + i * 30, y1=1, x2=20 + i * 30, y2=20)
            for i in range(count)
        ),
    )


def save_model_draft(
    db: Database,
    task: ProductionTask,
    record: AnnotationRecord | None = None,
    *,
    version: str = "1",
) -> str:
    """Append a model draft to the task's current revision and return its ID."""
    with db.session() as session:
        row = require_task(session, task.id)
        revision = append_revision(
            session,
            row,
            SaveRevisionParams(
                task_id=task.id,
                request_id=new_id(),
                previous_revision_id=row.latest_revision_id,
                annotation=record or box_record(task),
                source="model",
                model_name="source-model",
                model_version=version,
                confidence=0.6,
            ),
            "operator",
        )
        session.commit()
        return revision.id


def submit_human_revision(
    db: Database,
    task: ProductionTask,
    record: AnnotationRecord,
    *,
    reviewer: str | None = "independent",
    personal: bool = False,
) -> str:
    """Submit a human revision and optionally record approval by the selected reviewer."""
    with db.session() as session:
        if not personal:
            assign_tasks(
                session, AssignTasksParams(request_id=new_id(), task_ids=(task.id,), actor="author")
            )
        row = require_task(session, task.id)
        revision = append_revision(
            session,
            row,
            SaveRevisionParams(
                request_id=new_id(),
                task_id=task.id,
                previous_revision_id=row.latest_revision_id,
                annotation=record.model_copy(update={"annotator_id": "author"}),
            ),
            "author",
        )
        submit_task(session, SubmitTaskParams(request_id=new_id(), task_id=task.id), "author")
        if reviewer is not None:
            review_task(
                session,
                ReviewTaskParams(
                    request_id=new_id(),
                    task_id=task.id,
                    revision_id=revision.id,
                    decision="approve",
                    issues=(_PRIVATE,),
                ),
                reviewer,
            )
        session.commit()
        return revision.id


def _read(db: Database, task: ProductionTask, limit: int = 3) -> FunctionResult:
    return invoke_function(
        db,
        "production_precedents",
        JsonDocument({"project_id": task.project_id, "task_id": task.id, "limit": limit}),
    )


def _result(db: Database, task: ProductionTask) -> ProductionPrecedents:
    return ProductionPrecedents.model_validate(_read(db, task).data)


def test_independent_edit_has_exact_evidence_without_annotation_or_review_text(
    db: Database,
) -> None:
    """Follow the nearest model ancestor and pin every displayed identity without mutating it."""
    project, (target, source, control) = production_fixture(db, "group")
    target_id = save_model_draft(db, target)
    old = save_model_draft(db, source, version="older")
    model = save_model_draft(db, source)
    human = submit_human_revision(db, source, box_record(source, left=2))
    (review,) = list_reviews(db, source.id)
    save_model_draft(db, control)
    submit_human_revision(db, control, box_record(control))
    before = list_revisions(db, source.id)
    response = _read(db, target)
    assert response == _read(db, target)
    data = ProductionPrecedents.model_validate(response.data)
    assert (data.dataset_id, data.version_id) == (project.dataset_id, project.version_id)
    assert (data.task_id, data.file_id, data.revision_id) == (
        target.id,
        target.sample_id,
        target_id,
    )
    assert (data.status, data.changed_tasks, data.unchanged_tasks) == ("matched", 1, 1)
    example, unchanged = data.examples
    assert unchanged.change == "unchanged"
    assert (example.task_id, example.file_id) == (source.id, source.sample_id)
    assert (example.model_revision_id, example.human_revision_id) == (model, human)
    assert example.review_id == review.id
    assert (example.kind, example.category, example.change) == ("box", "cat", "geometry")
    assert (example.before_count, example.after_count) == (1, 1)
    raw = response.model_dump_json()
    for secret in (_PRIVATE, old, "independent", "source-model", "author", '"x1"', "generated/"):
        assert secret not in raw
    assert get_task(db, target.id).latest_revision_id == target_id
    assert list_revisions(db, source.id) == before
    assert list_reviews(db, source.id) == (review,)


def test_opposing_examples_survive_truncation_in_counts_and_grant_refs(db: Database) -> None:
    """Do not imply a universal instruction or drop source grants when the caller asks for one."""
    project, (target, more, fewer, same) = production_fixture(db, "group", count=4)
    for task in (target, more, fewer, same):
        save_model_draft(db, task)
    submit_human_revision(db, more, box_record(more, 2))
    submit_human_revision(db, fewer, box_record(fewer, 0))
    submit_human_revision(db, same, box_record(same))
    output = _result(db, target)
    assert output.status == "conflicting"
    assert output.conflicting
    assert not output.automatic_application
    assert not output.truncated
    assert [item.change for item in output.examples] == ["decreased", "increased", "unchanged"]
    assert [(item.before_count, item.after_count) for item in output.examples] == [
        (1, 0),
        (1, 2),
        (1, 1),
    ]
    truncated = _read(db, target, 1)
    assert ProductionPrecedents.model_validate(truncated.data) == output.model_copy(
        update={"examples": output.examples[:1], "truncated": True}
    )
    refs = {(ref.asset_type, ref.asset_id, ref.version) for ref in truncated.asset_refs}
    assert ("dataset", project.dataset_id, project.version_id) in refs
    assert ("version", project.version_id, project.version_id) in refs
    assert ("project", project.id, None) in refs
    for task in (target, more, fewer, same):
        assert ("production_task", task.id, None) in refs
        assert ("file", task.sample_id, project.version_id) in refs
    for item in output.examples:
        assert ("annotation_revision", item.model_revision_id, None) in refs
        assert ("annotation_revision", item.human_revision_id, None) in refs
        assert ("review", item.review_id, None) in refs


def test_reopened_unreviewed_self_reviewed_and_model_mismatch_are_excluded(db: Database) -> None:
    """Only an independently approved current human head of a matching model can contribute."""
    _, (target, source, own, unreviewed, other) = production_fixture(db, "group", count=5)
    for task in (target, source, own, unreviewed, other):
        save_model_draft(db, task)
    save_model_draft(db, other, version="2")
    submit_human_revision(db, other, box_record(other, 0))
    submit_human_revision(db, own, box_record(own, 0), reviewer="author")
    submit_human_revision(db, unreviewed, box_record(unreviewed, 0), reviewer=None)
    submit_human_revision(db, source, box_record(source))
    only = _result(db, target)
    assert (only.status, only.unchanged_tasks) == ("unchanged_only", 1)
    with db.session() as session:
        reopen_task(
            session, ReopenTaskParams(request_id=new_id(), task_id=source.id, reason="edit")
        )
        session.commit()
    assert _result(db, target).status == "no_match"
    assert _result(db, own).status == "no_model_draft"


def test_personal_auto_approval_is_not_an_independent_review(db: Database) -> None:
    """An approved personal edit without a review cannot become a precedent."""
    _, (target, source, empty) = production_fixture(db)
    save_model_draft(db, target)
    save_model_draft(db, source)
    submit_human_revision(db, source, box_record(source, 0), personal=True, reviewer=None)
    assert get_task(db, source.id).state == "approved"
    assert _result(db, target).status == "no_match"
    assert _result(db, empty).status == "no_model_draft"
    save_model_draft(db, empty, box_record(empty, 0))
    assert _result(db, empty).status == "unsupported"


def test_no_inference_from_absent_annotation_kinds_or_wrong_project(db: Database) -> None:
    """Unrecorded object types are distinct from an explicitly reviewed empty list."""
    project, (target, source, classification) = production_fixture(db, "group")
    save_model_draft(db, target)
    save_model_draft(db, source)
    submit_human_revision(
        db, source, AnnotationRecord(sample_id=source.sample_id, annotator_id="a", labels=("cat",))
    )
    save_model_draft(
        db,
        classification,
        AnnotationRecord(sample_id=classification.sample_id, annotator_id="model", labels=("cat",)),
    )
    submit_human_revision(
        db,
        classification,
        AnnotationRecord(sample_id=classification.sample_id, annotator_id="a", labels=()),
    )
    assert _result(db, target).status == "no_match"
    _, (foreign, *_) = production_fixture(db, "group")
    with pytest.raises(NotFoundError):
        production_precedents(
            db, ProductionPrecedentsParams(project_id=project.id, task_id=foreign.id)
        )


def test_version_grant_checked_on_every_tool_read(db: Database) -> None:
    """A revoked query grant blocks the same query on its next read."""
    project, (target, source, _) = production_fixture(db, "group")
    save_model_draft(db, target)
    save_model_draft(db, source)
    submit_human_revision(db, source, box_record(source, 2))
    policy = publish(db, AssetRef(asset_id=project.dataset_id, version=project.version_id))
    with pytest.raises(AuthorizationError):
        _read(db, target)
    grant_id = grant(db, policy, "valid", "query")
    assert grant_id is not None
    assert _result(db, target).changed_tasks == 1
    revoke(db, grant_id)
    with pytest.raises(AuthorizationError):
        _read(db, target)


@pytest.mark.parametrize("limit", [0, 6, True, "3"])
def test_limits_are_strict_and_bounded(limit: object) -> None:
    """Inputs cannot request a bulk download or coerce booleans into example counts."""
    with pytest.raises(ValidationError):
        ProductionPrecedentsParams.model_validate(
            {"project_id": "p", "task_id": "t", "limit": limit}
        )


def test_latest_approval_round_supersedes_earlier_decision(db: Database) -> None:
    """An old approval is never reused after the final reference has been reopened."""
    _, (source, target, _) = production_fixture(db, "group")
    model = save_model_draft(db, source)
    first = submit_human_revision(db, source, box_record(source, 2))
    save_model_draft(db, target)
    assert _result(db, target).examples[0].human_revision_id == first
    with db.session() as session:
        reopen_task(session, ReopenTaskParams(request_id=new_id(), task_id=source.id, reason="fix"))
        session.commit()
    assert _result(db, target).status == "no_match"
    final = submit_human_revision(db, source, box_record(source, 0))
    (example,) = _result(db, target).examples
    assert example.change == "decreased"
    assert (example.model_revision_id, example.human_revision_id) == (model, final)
    latest = next(item for item in list_reviews(db, source.id) if item.round == 1)
    assert example.review_id == latest.id


def test_attribute_delta_and_read_time_do_not_expose_values(db: Database) -> None:
    """The currently reviewed reference can postdate the queried draft and still guide review."""
    _, (target, source, _) = production_fixture(db, "group")
    save_model_draft(db, target)
    save_model_draft(db, source)
    assert _result(db, target).status == "no_match"
    record = box_record(source)
    assert record.boxes
    updated = record.boxes[0].model_copy(update={"attributes": {"private-key": "private-value"}})
    submit_human_revision(db, source, record.model_copy(update={"boxes": (updated,)}))
    result = _result(db, target)
    assert result.examples[0].change == "attributes"
    assert "private-" not in result.model_dump_json()


def test_sample_exemption_is_not_an_approval(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    """An unchanged draft passing risk-based sampling must not appear as a reviewed control."""
    project, (target, source, _) = production_fixture(db, "group")
    with db.session() as session:
        configure_project(
            session,
            ConfigureProjectParams(
                project_id=project.id, request_id=new_id(), review_sample_rate=0.1
            ),
        )
        session.commit()

    def skip_sample(*_args: object) -> float:
        return 0.9

    monkeypatch.setattr("datakeel.storage.production_ai_review.sample_draw", skip_sample)
    save_model_draft(db, target)
    save_model_draft(db, source)
    submit_human_revision(db, source, box_record(source), reviewer=None)
    assert get_task(db, source.id).state == "approved"
    assert not list_reviews(db, source.id)
    assert _result(db, target).status == "no_match"


def test_legacy_frame_skips_examples_without_opening_images(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stored-frame revision cannot supply a display-coordinate correction."""
    _, (target, source, _) = production_fixture(db, "group")
    with monkeypatch.context() as legacy:
        legacy.setattr("datakeel.storage.production_revisions.DISPLAY_FRAME", None)
        save_model_draft(db, source)
    submit_human_revision(db, source, box_record(source, left=2))
    save_model_draft(db, target)

    def reject(*_args: object) -> None:
        pytest.fail("Precedent reads must not resolve legacy pixels")

    monkeypatch.setattr("datakeel.storage.annotation_frames.file_geometry", reject)
    assert _result(db, target).status == "no_match"


def test_history_read_batches_sql_queries(db: Database) -> None:
    """The number of read statements is independent of the number of reference tasks."""
    project, (target, *others) = production_fixture(db, "group", count=9)
    save_model_draft(db, target)
    query = ProductionPrecedentsParams(project_id=project.id, task_id=target.id)

    def count_reads() -> int:
        reads: list[str] = []

        def track(_connection: object, _cursor: object, statement: str, *_args: object) -> None:
            if statement.lstrip().upper().startswith("SELECT"):
                reads.append(statement)

        event.listen(db.engine, "before_cursor_execute", track)
        try:
            production_precedents(db, query)
        finally:
            event.remove(db.engine, "before_cursor_execute", track)
        return len(reads)

    empty = count_reads()
    for task in others:
        save_model_draft(db, task)
        submit_human_revision(db, task, box_record(task, 2))
    assert production_precedents(db, query).result.changed_tasks == len(others)
    assert count_reads() == empty


def test_human_added_category_survives_a_shared_unchanged_category_and_opposing_edit(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A newly drawn dog is a count increase even when every cat box is identical."""
    labels = LabelSet(
        id=new_id(),
        version=1,
        name="Pets",
        labels=(ProductionLabel(id="cat", name="Cat"), ProductionLabel(id="dog", name="Dog")),
        published=True,
        created_at=utcnow(),
    )
    monkeypatch.setattr("tests.production_helpers._labels", lambda: labels)
    _, (target, added, removed) = production_fixture(db, "group")

    def pets(task: ProductionTask) -> AnnotationRecord:
        cat = box_record(task)
        dog = AnnotationBox(category="dog", x1=30, y1=1, x2=50, y2=20)
        return cat.model_copy(update={"boxes": (*(cat.boxes or ()), dog)})

    save_model_draft(db, target, pets(target))
    save_model_draft(db, added)
    submit_human_revision(db, added, pets(added))
    result = _result(db, target)
    assert (result.status, result.changed_tasks, result.unchanged_tasks) == ("matched", 1, 0)
    (example,) = result.examples
    assert (example.category, example.change) == ("dog", "increased")
    assert (example.before_count, example.after_count) == (0, 1)

    save_model_draft(db, removed, pets(removed))
    submit_human_revision(db, removed, box_record(removed))
    conflict = _result(db, target)
    assert conflict.status == "conflicting"
    assert {(x.category, x.change) for x in conflict.examples} == {
        ("dog", "increased"),
        ("dog", "decreased"),
    }


def test_only_an_explicit_empty_model_collection_establishes_a_zero_count(db: Database) -> None:
    """An absent model box field gives no evidence for a human count increase."""
    _, (target, unknown, empty) = production_fixture(db, "group")
    save_model_draft(db, target)
    classification = AnnotationRecord(
        sample_id=unknown.sample_id, annotator_id="source-model", labels=("cat",)
    )
    save_model_draft(db, unknown, classification)
    submit_human_revision(db, unknown, box_record(unknown))
    assert _result(db, target).status == "no_match"
    save_model_draft(db, empty, box_record(empty, 0))
    submit_human_revision(db, empty, box_record(empty))
    (example,) = _result(db, target).examples
    assert (example.task_id, example.change) == (empty.id, "increased")
    assert (example.before_count, example.after_count) == (0, 1)


def test_polygon_boundary_ignores_start_vertex_and_direction_but_preserves_adjacency(
    db: Database,
) -> None:
    """Rotating or reversing one ring is a control. Reconnecting the same vertices is an edit."""
    _, (target, rotated, reversed_ring, reconnected) = production_fixture(db, "group", count=4)
    vertices = tuple(
        AnnotationPoint(x=x, y=y) for x, y in ((5, 5), (45, 5), (45, 45), (5, 45), (20, 20))
    )

    def polygon(task: ProductionTask, points: tuple[AnnotationPoint, ...]) -> AnnotationRecord:
        return AnnotationRecord(
            sample_id=task.sample_id,
            annotator_id="source-model",
            polygons=(AnnotationPolygon(category="cat", points=points),),
        )

    for task in (target, rotated, reversed_ring, reconnected):
        save_model_draft(db, task, polygon(task, vertices))
    submit_human_revision(db, rotated, polygon(rotated, vertices[2:] + vertices[:2]))
    submit_human_revision(db, reversed_ring, polygon(reversed_ring, vertices[::-1]))
    changed = (*vertices[:3], vertices[4], vertices[3])
    submit_human_revision(db, reconnected, polygon(reconnected, changed))
    result = _result(db, target)
    assert (result.changed_tasks, result.unchanged_tasks) == (1, 2)
    assert {item.task_id: item.change for item in result.examples} == {
        rotated.id: "unchanged",
        reversed_ring.id: "unchanged",
        reconnected.id: "geometry",
    }
