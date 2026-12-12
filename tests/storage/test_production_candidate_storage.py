# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Keep candidate bytes off the workbench read path and bound them to a paid draft."""

import hashlib
import json
from collections import deque
from pathlib import Path

import httpx
import pytest
from sqlalchemy import event, select

from datakeel.core.data_asset_models import AccessContext
from datakeel.core.errors import ConflictError, NotFoundError
from datakeel.core.production_candidates import RevisionCandidates
from datakeel.core.production_catalog_models import PrelabelRun
from datakeel.core.production_models import ProductionTask, Project
from datakeel.core.workbench_models import WorkbenchProjectQuery
from datakeel.prelabel import use_transport
from datakeel.storage.database import Database
from datakeel.storage.evidence_artifacts import CandidateArtifact, publish_candidates
from datakeel.storage.objects import LocalStore
from datakeel.storage.production_queries import list_revisions
from datakeel.storage.production_rows import ProductionRevisionRow
from datakeel.storage.workbench_reads import revision_candidates, workbench_project
from tests.prelabel_support import (
    CREDENTIAL_ENV,
    FIXTURE_CREDENTIAL,
    cloud_model,
    seed_cloud_project,
)
from tests.workbench_helpers import run_action

_CALLER = AccessContext(actor="local", entry="ask", scope="query")
_TILES = {"tile_size": 80, "overlap": 16, "min_confidence": 0.8}
_UNIT_PRICE = 0.003


@pytest.fixture(autouse=True)
def _fixtures(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CREDENTIAL_ENV, FIXTURE_CREDENTIAL)

    # Distinct images with identical geometry make an accidental cross-task lookup plausible.
    def same_width(_index: int) -> int:
        return 96

    monkeypatch.setattr("tests.prelabel_support.image_width", same_width)


def _run(
    db: Database, directory: Path, *, images: int = 1, proposals: int = 1
) -> tuple[Project, tuple[ProductionTask, ...], PrelabelRun]:
    project, tasks = seed_cloud_project(db, directory / "images", count=images)
    model = cloud_model(tiling=_TILES, cross_check=False)
    model["unit_price"] = _UNIT_PRICE
    run_action(db, "register_model", {"model": model})
    item = {"label": "Cat", "box": [100, 150, 350, 430], "confidence": 0.13}
    content = json.dumps({"objects": [item] * proposals})

    def answer(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 400, "completion_tokens": 50},
            },
        )

    with use_transport(httpx.MockTransport(answer)):
        result = run_action(
            db, "run_prelabel", {"project_id": project.id, "model_id": "vision", "budget": 100}
        )
    return project, tasks, PrelabelRun.model_validate(result.root)


def _reference(db: Database, task: ProductionTask) -> tuple[str, str]:
    with db.session() as session:
        row = session.scalars(
            select(ProductionRevisionRow).where(ProductionRevisionRow.task_id == task.id)
        ).one()
        digest = row.payload["candidate_snapshot"]
        assert isinstance(digest, str)
        assert len(digest) == 64
        return row.id, digest


def test_paging_reads_only_small_revisions_and_no_candidate_objects(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A one-task page must not expand thousands of discarded boxes across the project."""
    project, tasks, run = _run(db, tmp_path, images=4, proposals=500)
    assert run.completed_images == 4, run.failures
    loaded: list[int] = []
    reads: list[str] = []
    original = LocalStore.materialize

    def track_read(store: LocalStore, key: str) -> Path:
        reads.append(key)
        return original(store, key)

    def track_revision(row: ProductionRevisionRow, _context: object) -> None:
        loaded.append(len(json.dumps(row.payload)))

    monkeypatch.setattr(LocalStore, "materialize", track_read)
    event.listen(ProductionRevisionRow, "load", track_revision)
    try:
        page = workbench_project(db, project.id, _CALLER, WorkbenchProjectQuery(limit=1))
    finally:
        event.remove(ProductionRevisionRow, "load", track_revision)
    (task,) = page.tasks
    assert len(loaded) <= len(tasks) + 1  # Agreement over all samples plus this page's risk.
    assert max(loaded) < 4096
    assert page.task_risks[0].task_id == task.id
    assert page.prelabel_spend[0].cost == page.prelabel_progress[0].spent == run.cost
    revision_id, digest = _reference(db, task)
    assert digest not in page.model_dump_json()
    assert not list_revisions(db, task.id)[0].annotation.boxes
    assert not reads
    snapshot, _, _ = revision_candidates(db, task.id, revision_id, _CALLER)
    assert reads == [f"candidates/{digest[:2]}/{digest}.json"]
    assert len(snapshot.pool.candidates) == snapshot.pool.counts.low_confidence == 1500
    content = snapshot.model_dump_json().encode()
    assert len(content) > 400_000
    assert digest == hashlib.sha256(content).hexdigest()


@pytest.mark.parametrize("damage", ["missing", "corrupt", "oversized"])
def test_missing_or_changed_snapshot_is_not_an_empty_pool(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, damage: str
) -> None:
    """Changing even whitespace invalidates the published byte digest."""
    _, (task,), _ = _run(db, tmp_path)
    revision_id, digest = _reference(db, task)
    path = LocalStore().materialize(f"candidates/{digest[:2]}/{digest}.json")
    if damage == "missing":
        path.rename(tmp_path / "removed.json")
    elif damage == "corrupt":
        path.write_bytes(path.read_bytes() + b" ")
    else:
        monkeypatch.setattr("datakeel.storage.evidence_artifacts._MAX_CANDIDATE_BYTES", 1)
    with pytest.raises(ConflictError, match="Invalid saved candidate evidence"):
        revision_candidates(db, task.id, revision_id, _CALLER)
    assert list_revisions(db, task.id)[0].candidate_pool_status == "available"


def test_foreign_snapshot_rejected_even_with_matching_geometry_and_identical_pools(
    db: Database, tmp_path: Path
) -> None:
    """Simulate swapped references in memory without updating immutable database rows."""
    _, (first, second), _ = _run(db, tmp_path, images=2)
    first_revision, first_digest = _reference(db, first)
    second_revision, second_digest = _reference(db, second)
    left, _, _ = revision_candidates(db, first.id, first_revision, _CALLER)
    right, _, _ = revision_candidates(db, second.id, second_revision, _CALLER)
    assert left.pool == right.pool
    assert first_digest != second_digest

    def swap_reference(row: ProductionRevisionRow, _context: object) -> None:
        row.payload["candidate_snapshot"] = second_digest

    event.listen(ProductionRevisionRow, "load", swap_reference)
    try:
        with pytest.raises(ConflictError, match="another revision"):
            revision_candidates(db, first.id, first_revision, _CALLER)
    finally:
        event.remove(ProductionRevisionRow, "load", swap_reference)


@pytest.mark.parametrize("field", ["task_id", "id", "candidate_snapshot"])
def test_invalid_revision_identity_or_reference_does_not_open_an_object(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    """Treat the private reference as a digest only after checking the authorized identity."""
    _, (task,), run = _run(db, tmp_path)

    def invalidate(row: ProductionRevisionRow, _context: object) -> None:
        row.payload[field] = "../invalid-reference"

    def forbid_object_access(_store: LocalStore, _key: str) -> Path:
        pytest.fail("Malformed identity or digest triggered an object read")

    monkeypatch.setattr(LocalStore, "materialize", forbid_object_access)
    event.listen(ProductionRevisionRow, "load", invalidate)
    try:
        with pytest.raises(ConflictError, match="Invalid saved candidate evidence"):
            revision_candidates(db, task.id, run.revision_ids[0], _CALLER)
    finally:
        event.remove(ProductionRevisionRow, "load", invalidate)


def test_wrong_model_version_rejected_before_publishing_the_draft(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Even a valid immutable object cannot be attached to a different model version."""

    def wrong_version(snapshot: RevisionCandidates) -> CandidateArtifact:
        return publish_candidates(snapshot.model_copy(update={"model_version": "other"}))

    monkeypatch.setattr(
        "datakeel.storage.production_cloud_labeling.publish_candidates", wrong_version
    )
    _, (task,), run = _run(db, tmp_path)
    assert run.failures[0].code == "revision_rejected"
    assert not list_revisions(db, task.id)
    assert run.cost == pytest.approx(sum(call.cost for call in run.calls) + _UNIT_PRICE)


@pytest.mark.parametrize("cause", ["storage", "size"])
def test_unpublished_evidence_fails_only_the_image_and_preserves_billing(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cause: str
) -> None:
    """All provider calls and the per-image fee survive an object publication failure."""
    original = LocalStore.put
    failures = deque([True, False])

    def no_space(store: LocalStore, path: Path, key: str) -> str:
        if key.startswith("candidates/") and failures.popleft():
            raise OSError(str(path))
        return original(store, path, key)

    if cause == "storage":
        monkeypatch.setattr(LocalStore, "put", no_space)
    else:
        monkeypatch.setattr("datakeel.storage.evidence_artifacts._MAX_CANDIDATE_BYTES", 1)
    images = 2 if cause == "storage" else 1
    project, tasks, run = _run(db, tmp_path, images=images)
    assert len(run.calls) == 3 * images
    assert run.input_tokens == 1200 * images
    assert run.output_tokens == 150 * images
    assert run.cost == pytest.approx(sum(call.cost for call in run.calls) + _UNIT_PRICE * images)
    assert run.failed_images == 1
    assert run.completed_images == images - 1
    assert run.failures[0].code == "candidate_storage_failed"
    assert "datakeel-evidence-" not in run.failures[0].message
    for task in tasks:
        if task.sample_id == run.failures[0].sample_id:
            assert not list_revisions(db, task.id)
        else:
            snapshot, _, _ = revision_candidates(db, task.id, run.revision_ids[0], _CALLER)
            assert snapshot.sample_id == task.sample_id
    page = workbench_project(db, project.id, _CALLER)
    assert page.prelabel_spend[0].cost == run.cost
    assert page.prelabel_progress[0].failed_images == 1


def test_over_limit_cloud_run_keeps_draft_without_publishing_partial_pool(
    db: Database, tmp_path: Path
) -> None:
    """Candidate count limits are a declared omission, distinct from a failed publication."""
    _, (task,), run = _run(db, tmp_path, proposals=690)
    assert run.completed_images == 1, run.failures
    (revision,) = list_revisions(db, task.id)
    assert revision.candidate_pool_status == "over_limit"
    assert not (LocalStore().root / "candidates").exists()
    with pytest.raises(NotFoundError):
        revision_candidates(db, task.id, revision.id, _CALLER)
