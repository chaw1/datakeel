# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Generate reviewable workflow history and one measured offline evaluation for the browser."""

from datakeel.core.models import JsonDocument
from datakeel.core.workflow_models import WorkflowStart
from datakeel.dataset_store.dataset_service import import_paths
from datakeel.harness.evaluation import run_evaluation
from datakeel.runtime.workflow_service import start_workflow
from datakeel.storage.database import Database
from scripts.e2e_local import fixture_home


def main() -> None:
    """Use the runner's isolated home and drive the same services used by the application."""
    directory = fixture_home() / "e2e-workflows"
    directory.mkdir()
    empty, healthy = directory / "empty.txt", directory / "healthy.txt"
    empty.write_text("", encoding="utf-8")
    healthy.write_text(
        "Complete generated field observation for workflow review.", encoding="utf-8"
    )
    db = Database()
    try:
        dataset = import_paths(db, "Workflow review sample", [empty, healthy])
        for workflow, inputs, expected in (
            ("release-readiness", JsonDocument({"dataset_id": dataset.id}), "SUCCEEDED"),
            (
                "low-quality-cleanup",
                JsonDocument({"dataset_id": dataset.id, "quality_max": 0}),
                "PAUSED",
            ),
        ):
            request = WorkflowStart(inputs=inputs, idempotency_key=f"e2e-{workflow}")
            result = list(start_workflow(db, workflow, request))[-1].run
            if result.status != expected:
                msg = f"{workflow}: expected {expected}, got {result.status}: {result.error}"
                raise RuntimeError(msg)
        evaluation = run_evaluation(db, "fake", case_ids=("01-read-only",))
        if evaluation.passed != 1 or evaluation.total != 1:
            msg = f"Offline evaluation failed: {evaluation.cases[0].failures}"
            raise RuntimeError(msg)
    finally:
        db.engine.dispose()


if __name__ == "__main__":
    main()
