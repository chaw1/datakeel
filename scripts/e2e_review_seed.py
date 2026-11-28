# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Prepare two tiny immutable snapshots with known train/test distributions for browser review."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PIL import Image

from datakeel.actions.models import ExecuteRequest
from datakeel.actions.service import execute_plan, prepare_action
from datakeel.core.models import JsonDocument
from datakeel.core.training_models import SplitRequest
from datakeel.dataset_store.dataset_service import list_versions
from datakeel.storage.database import Database
from datakeel.storage.evidence_import import import_evidence_samples
from datakeel.storage.training_store import create_split
from scripts.e2e_local import fixture_home

if TYPE_CHECKING:
    from pathlib import Path

    from datakeel.datasets.views import VersionView

DATASET_NAME = "E2E delivery review"


def _corrected_version(db: Database, dataset_id: str, baseline: VersionView) -> str:
    retained = [item.id for item in baseline.manifest if "duplicate" not in item.filename]
    selection = {
        "dataset_id": dataset_id,
        "version_ids": [baseline.id],
        "filters": [{"field": "id", "operator": "in", "value": retained}],
        "object_type": "file",
    }
    plan = prepare_action(
        db, "create_version_from_selection", JsonDocument.model_validate({"selection": selection})
    )
    result = execute_plan(db, plan.id, ExecuteRequest(plan_digest=plan.plan_digest))
    if result.receipt is None or result.status != "SUCCEEDED":
        msg = f"Could not create the corrected fixture version: {result.status}"
        raise RuntimeError(msg)
    return result.receipt.outputs[0].asset_id


def seed_review(db: Database, directory: Path) -> None:
    """Import a duplicate across splits, then freeze the correction and both split manifests."""
    for split, name, color in (
        ("train", "left", "navy"),
        ("test", "duplicate", "navy"),
        ("test", "right", "orange"),
    ):
        folder = directory / split
        folder.mkdir(parents=True, exist_ok=True)
        with Image.new("RGB", (16, 16), color) as image:
            image.save(folder / f"{name}.png")
    dataset = import_evidence_samples(db, DATASET_NAME, directory)
    baseline = list_versions(db, dataset.id)[0]
    policy = SplitRequest(name="Delivery review", source="directory")
    create_split(db, dataset.id, baseline.id, policy)
    candidate = _corrected_version(db, dataset.id, baseline)
    create_split(db, dataset.id, candidate, policy)


def main() -> None:
    """Add the delivery fixture to the local SQLite demo selected by the orchestrator."""
    home = fixture_home()
    db = Database()
    try:
        seed_review(db, home / "e2e-delivery")
    finally:
        db.engine.dispose()


if __name__ == "__main__":
    main()
