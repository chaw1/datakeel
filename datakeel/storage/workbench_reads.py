# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Assemble workbench views from existing production facts and native source grants."""

import mimetypes
from pathlib import Path
from typing import cast
from urllib.parse import quote

from sqlalchemy import select

from datakeel.core.data_asset_models import AccessContext
from datakeel.core.errors import ConflictError, NotFoundError, ValidationError
from datakeel.core.models import AssetRef, FileItem
from datakeel.core.production_candidates import RevisionCandidates
from datakeel.core.production_models import ProductionTask, Project
from datakeel.core.workbench_models import (
    WorkbenchIndex,
    WorkbenchProject,
    WorkbenchProjectQuery,
    WorkbenchSample,
    WorkbenchTask,
    WorkbenchTaskRisk,
)
from datakeel.dataset_store.dataset_service import authorize_download, materialize_download
from datakeel.dataset_store.display_order import ordered_task_rows
from datakeel.dataset_store.image_geometry import read_geometry
from datakeel.datasets.views import FileView
from datakeel.storage.annotation_frames import stored_revision
from datakeel.storage.annotation_store import require_annotation_version
from datakeel.storage.data_asset_access import require_access, skip_protected
from datakeel.storage.database import Database
from datakeel.storage.evidence_artifacts import ARTIFACT_ERRORS, load_candidates
from datakeel.storage.identity_authorization import effective_scopes
from datakeel.storage.production_catalog import require_label_set
from datakeel.storage.production_prelabel_reads import prelabel_summary, task_ai_review
from datakeel.storage.production_queries import (
    get_project,
    get_task,
    list_assignments,
    list_packages,
    list_projects,
    list_reviews,
    list_revisions,
    project_progress,
)
from datakeel.storage.production_rows import ProductionRevisionRow, ProductionTaskRow
from datakeel.storage.production_separation import exclude_own_work
from datakeel.storage.production_statistics import (
    annotator_workload,
    confidence_distribution,
    production_agreement,
    production_prelabel_accuracy,
)
from datakeel.storage.production_tasks import task_view
from datakeel.storage.production_template_versions import (
    latest_label_set_version,
    latest_template,
    locked_template,
)
from datakeel.storage.production_tiers import project_thresholds
from datakeel.storage.workbench_risk import review_order, task_risks
from datakeel.storage.workbench_samples import (
    matches_search,
    name_tasks,
    named_tasks,
    sample_names,
)


def workbench_index(db: Database, caller: AccessContext) -> WorkbenchIndex:
    """Filter project discovery with the same source-grant policy used by production tools."""
    projects = list_projects(db)
    hidden = skip_protected(
        db,
        [
            (project.id, (AssetRef(asset_type="project", asset_id=project.id),))
            for project in projects
        ],
        caller,
    )
    blocked: set[str] = set(hidden.ids) if hidden else set()
    with db.session() as session:
        scopes = effective_scopes(session, caller.actor)
    return WorkbenchIndex(
        actor=caller.actor,
        zero_users=scopes.zero_users,
        effective_scopes=scopes,
        projects=tuple(project for project in projects if project.id not in blocked),
    )


def _tasks(
    db: Database,
    project: Project,
    caller: AccessContext,
    query: WorkbenchProjectQuery,
) -> tuple[tuple[ProductionTask, ...], tuple[WorkbenchTaskRisk, ...], dict[str, tuple[str, str]]]:
    with db.session() as session:
        statement = select(ProductionTaskRow).where(ProductionTaskRow.project_id == project.id)
        if query.package_id is not None:
            statement = statement.where(ProductionTaskRow.package_id == query.package_id)
        if query.view == "review":
            statement = statement.where(ProductionTaskRow.state.in_(("submitted", "in_review")))
            if project.workflow_tier == "team":
                statement = exclude_own_work(statement, caller.actor)
        elif query.view == "mine":
            statement = statement.where(ProductionTaskRow.annotator_id == caller.actor)
        names = sample_names(session, project)
        rows = ordered_task_rows(session, project.id, session.scalars(statement))
        tasks = tuple(
            task for task in map(task_view, rows) if matches_search(task, names, query.search)
        )
    if query.view == "review":
        risks = task_risks(db, tasks)
        return review_order(tasks, risks), risks, names
    return tasks, (), names


def _page(
    tasks: tuple[ProductionTask, ...], limit: int, cursor: str | None
) -> tuple[tuple[ProductionTask, ...], str | None]:
    start = 0
    if cursor:
        start = next((i + 1 for i, task in enumerate(tasks) if task.id == cursor), len(tasks))
    page = tasks[start : start + limit]
    return page, page[-1].id if page and start + limit < len(tasks) else None


def workbench_project(
    db: Database,
    project_id: str,
    caller: AccessContext,
    query: WorkbenchProjectQuery | None = None,
) -> WorkbenchProject:
    """Project existing P29 counters and measurements without maintaining a second state."""
    require_access(db, (AssetRef(asset_type="project", asset_id=project_id),), caller)
    query = query or WorkbenchProjectQuery()
    project = get_project(db, project_id)
    packages = list_packages(db, project_id)
    if query.package_id is not None and not any(p.id == query.package_id for p in packages):
        message = "Package was not found within the selected project"
        raise NotFoundError(message)
    with db.session() as session:
        labels = require_label_set(session, project.label_set_id, project.label_set_version)
        template = locked_template(session, project)
        latest = latest_template(session, project.template_id) if project.template_id else None
        latest_labels = latest_label_set_version(session, project.label_set_id)
        scopes = effective_scopes(session, caller.actor, project_id)
    tasks, risks, names = _tasks(db, project, caller, query)
    page, next_cursor = _page(tasks, query.limit, query.cursor)
    identities = {task.id for task in page}
    progress = project_progress(db, project_id)
    with db.session() as session:
        rework = named_tasks(session, project, progress.rework_task_ids)
        thresholds = project_thresholds(session, project)
    spend, recent = prelabel_summary(db, project_id)
    return WorkbenchProject(
        project=project,
        packages=packages,
        label_set=labels,
        template=template,
        latest_template=latest,
        latest_label_set_version=latest_labels,
        effective_scopes=scopes,
        progress=progress,
        workload=annotator_workload(db, project_id),
        confidence=confidence_distribution(db, project_id),
        agreement=production_agreement(db, project_id),
        prelabel_accuracy=production_prelabel_accuracy(db, project_id),
        tasks=page,
        task_risks=tuple(risk for risk in risks if risk.task_id in identities)
        if risks
        else task_risks(db, page),
        next_cursor=next_cursor,
        task_samples=name_tasks(page, names)
        + tuple(item for item in rework if item.task_id not in identities),
        confidence_thresholds=thresholds,
        prelabel_spend=spend,
        prelabel_progress=recent,
    )


def task_file(db: Database, task_id: str, caller: AccessContext) -> tuple[Project, FileView]:
    """Authorize the task and its version-pinned file without downloading image bytes."""
    require_access(db, (AssetRef(asset_type="production_task", asset_id=task_id),), caller)
    task = get_task(db, task_id)
    project = get_project(db, task.project_id)
    return project, authorize_download(
        db, project.dataset_id, task.sample_id, project.version_id, caller
    )


def task_source(db: Database, task_id: str, caller: AccessContext) -> tuple[Path, str]:
    """Materialize only when the caller needs pixels."""
    _, file = task_file(db, task_id, caller)
    source = materialize_download(file)
    return source.path, source.filename


def revision_candidates(
    db: Database, task_id: str, revision_id: str, caller: AccessContext
) -> tuple[RevisionCandidates, Project, FileView]:
    """Apply the workbench's task and pinned-file grants before looking up one private pool."""
    project, file = task_file(db, task_id, caller)
    with db.session() as session:
        row = session.get(ProductionRevisionRow, revision_id)
    if (
        row is None
        or row.task_id != task_id
        or row.project_id != project.id
        or row.payload.get("candidate_pool_status") != "available"
    ):
        message = "No saved candidate pool for this task revision"
        raise NotFoundError(message)
    try:
        revision = stored_revision(row)
        expected = (revision_id, task_id, file.id)
        if (revision.id, revision.task_id, revision.annotation.sample_id) != expected:
            raise ConflictError
        snapshot = load_candidates(row.payload.get("candidate_snapshot"))
    except ARTIFACT_ERRORS as error:
        message = "Invalid saved candidate evidence"
        raise ConflictError(message) from error
    if snapshot != RevisionCandidates.bind(revision, snapshot.pool):
        message = "Candidate pool belongs to another revision"
        raise ConflictError(message)
    return snapshot, project, file


def _sample(
    path: Path,
    name: str,
    task: ProductionTask,
    *,
    relative: str,
    text_sample: bool = False,
    duration_ms: int | None = None,
) -> WorkbenchSample:
    media_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
    if text_sample and not media_type.startswith("image/"):
        media_type = "text/plain"
    url = f"/api/production/tasks/{quote(task.id, safe='')}/content"
    width, height, text = None, None, None
    thumbnail = None
    if media_type.startswith("image/"):
        geometry = read_geometry(path)
        if geometry is not None:
            width, height = geometry.width, geometry.height
        thumbnail = url + "?thumbnail=true"
    elif media_type.startswith("text/"):
        try:
            text = path.read_bytes().decode("utf-8")
        except UnicodeError as error:
            message = "Workbench text samples must use UTF-8"
            raise ValidationError(message) from error
    return WorkbenchSample(
        id=task.sample_id,
        name=name,
        path=relative,
        media_type=media_type,
        text=text,
        image_width=width,
        image_height=height,
        duration_ms=duration_ms,
        content_url=url,
        thumbnail_url=thumbnail,
    )


def _source_duration(sample_id: str, manifest: list[dict[str, object]]) -> int | None:
    raw = next((item for item in manifest if item.get("id") == sample_id), None)
    if raw is None:
        return None
    probe = FileItem.model_validate(raw).metadata.get("media_probe")
    if not isinstance(probe, dict):
        return None
    duration = cast("dict[str, object]", probe).get("duration_ms")
    return (
        duration
        if isinstance(duration, int) and not isinstance(duration, bool) and duration > 0
        else None
    )


def workbench_task(db: Database, task_id: str, caller: AccessContext) -> WorkbenchTask:
    """Load a sample and immutable history after native project and file authorization."""
    path, name = task_source(db, task_id, caller)
    task = get_task(db, task_id)
    project = get_project(db, task.project_id)
    with db.session() as session:
        template = locked_template(session, project)
        _, relative = sample_names(session, project).get(task.sample_id, (name, name))
        version = require_annotation_version(session, project.dataset_id, project.version_id)
        duration_ms = _source_duration(task.sample_id, version.manifest)
    configured = template.component_config.get("components") if template else None
    text_sample = template is not None and (
        template.annotation_type == "text_span"
        or (isinstance(configured, list) and "text_span" in configured)
    )
    return WorkbenchTask(
        task=task,
        sample=_sample(
            path,
            name,
            task,
            relative=relative,
            text_sample=text_sample,
            duration_ms=duration_ms,
        ),
        revisions=tuple(
            sorted(list_revisions(db, task_id), key=lambda item: (item.created_at, item.id))
        ),
        reviews=tuple(
            sorted(list_reviews(db, task_id), key=lambda item: (item.created_at, item.id))
        ),
        assignments=list_assignments(db, task_id),
        ai_review=task_ai_review(db, task_id),
    )
