# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Project-page reads: measured prelabel spend per model and recent cloud run progress."""

from collections import defaultdict
from decimal import Decimal

from sqlalchemy import select

from datakeel.core.prelabel_models import AIReview, ModelSpend, PrelabelProgress
from datakeel.core.production_catalog_models import PrelabelRun
from datakeel.storage.database import Database
from datakeel.storage.production_ai_rows import latest_reviews
from datakeel.storage.production_catalog_rows import ProductionPrelabelRunRow


def _runs(db: Database, project_id: str) -> list[PrelabelRun]:
    query = select(ProductionPrelabelRunRow.payload).where(
        ProductionPrelabelRunRow.project_id == project_id
    )
    with db.session() as session:
        return [PrelabelRun.model_validate(payload) for payload in session.scalars(query)]


def prelabel_summary(
    db: Database, project_id: str
) -> tuple[tuple[ModelSpend, ...], tuple[PrelabelProgress, ...]]:
    """Read run payloads once for both measured spend and the workbench's recent progress."""
    runs = _runs(db, project_id)
    by_model: dict[str, list[PrelabelRun]] = defaultdict(list)
    for run in sorted(runs, key=lambda item: (item.created_at, item.id), reverse=True):
        by_model[run.model_id].append(run)
    totals = [
        ModelSpend(
            model_id=model,
            model_name=group[0].model_name,
            model_version=group[0].model_version,
            currency=next((run.currency for run in group if run.currency), ""),
            runs=len(group),
            images=sum(len(run.revision_ids) + len(run.failures) for run in group),
            input_tokens=sum(run.input_tokens for run in group),
            output_tokens=sum(run.output_tokens for run in group),
            cost=float(sum(Decimal(str(run.cost)) for run in group)),
        )
        for model, group in by_model.items()
    ]
    return tuple(sorted(totals, key=lambda item: (-item.cost, item.model_id))), _progress(runs, 5)


def prelabel_progress(
    db: Database, project_id: str, limit: int = 5
) -> tuple[PrelabelProgress, ...]:
    """Show the newest cloud runs, running ones first, as images done, failed and money spent."""
    return _progress(_runs(db, project_id), limit)


def _progress(project_runs: list[PrelabelRun], limit: int) -> tuple[PrelabelProgress, ...]:
    runs = [run for run in project_runs if run.provider == "cloud"]
    runs.sort(key=lambda run: (run.status != "running", -run.created_at.timestamp(), run.id))
    return tuple(
        PrelabelProgress(
            run_id=run.id,
            model_id=run.model_id,
            model_name=run.model_name,
            model_version=run.model_version,
            status=run.status,
            planned_images=run.planned_images,
            completed_images=run.completed_images,
            failed_images=run.failed_images,
            spent=run.cost,
            budget=run.budget,
            currency=run.currency,
            stopped=run.stopped is not None,
            held_drafts=run.held_drafts,
            started_at=run.created_at,
            updated_at=run.updated_at,
        )
        for run in runs[:limit]
    )


def task_ai_review(db: Database, task_id: str) -> AIReview | None:
    """Return the task's newest AI pre-review, whichever revision it scored."""
    with db.session() as session:
        return latest_reviews(session, (task_id,)).get(task_id)
