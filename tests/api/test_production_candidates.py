# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Check primary-only pool exports and policy experiments on real production revisions."""

from pathlib import Path

import httpx
import pytest

from datakeel.api.app import create_app
from datakeel.cli import parser
from datakeel.cli.production import dispatch
from datakeel.core.errors import AuthorizationError, ConflictError
from datakeel.core.models import AssetRef
from datakeel.core.prelabel_replay_models import CandidateReplay
from datakeel.core.production_candidates import RevisionCandidates
from datakeel.core.production_catalog_models import PrelabelRun
from datakeel.core.production_models import ProductionTask, Project
from datakeel.prelabel import use_transport
from datakeel.storage.database import Database
from datakeel.storage.production_queries import list_revisions
from tests.asgi_client import TestClient
from tests.assets.entry_helpers import grant, publish
from tests.prelabel_support import (
    BASE_URL,
    CREDENTIAL_ENV,
    FIXTURE_CREDENTIAL,
    FakeVision,
    cloud_model,
    seed_cloud_project,
)
from tests.workbench_helpers import run_action

_TILES = {"tile_size": 80, "overlap": 16, "nms_iou_threshold": 0.65, "min_confidence": 0.92}


@pytest.fixture(autouse=True)
def _credential(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CREDENTIAL_ENV, FIXTURE_CREDENTIAL)


def _seed(
    db: Database, path: Path, *, tiled: bool = True, count: int = 1, min_confidence: float = 0.92
) -> tuple[Project, tuple[ProductionTask, ...], PrelabelRun, FakeVision]:
    project, tasks = seed_cloud_project(db, path / "images", count=count)
    tiles = {**_TILES, "min_confidence": min_confidence}
    model = cloud_model(tiling=tiles if tiled else None, cross_check=True)
    model["name"] = "fixture:smile:vision"
    run_action(db, "register_model", {"model": model})
    fake = FakeVision()
    with use_transport(httpx.MockTransport(fake)):
        result = run_action(
            db, "run_prelabel", {"project_id": project.id, "model_id": "vision", "budget": 100}
        )
    run = PrelabelRun.model_validate(result.root)
    assert run.completed_images == count, run.failures
    assert "candidate_snapshot" not in result.model_dump_json()
    return project, tasks, run, fake


def _route(task_id: str, revision_id: str) -> str:
    return f"/api/production/tasks/{task_id}/revisions/{revision_id}/candidates"


def test_roundtrip_only_primary_proposals_and_change_one_policy_knob(
    db: Database, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Both transports expose the same pool; replay never mutates drafts or recontacts a model."""
    _, (task,), run, fake = _seed(db, tmp_path)
    (revision_id,) = run.revision_ids
    route = _route(task.id, revision_id)
    before = list_revisions(db, task.id)
    assert len(fake.requests) == 4
    assert before[0].candidate_pool_status == "available"
    assert not before[0].annotation.boxes
    with TestClient(create_app(db)) as client, use_transport(httpx.MockTransport(fake)):
        history = client.get(f"/api/production/tasks/{task.id}/workbench")
        assert history.json()["revisions"][0]["candidate_pool_status"] == "available"
        assert "candidate_snapshot" not in history.text
        response = client.get(route)
        assert response.status_code == 200, response.text
        for secret in (BASE_URL, FIXTURE_CREDENTIAL, CREDENTIAL_ENV, "data:image", "prompt"):
            assert secret not in response.text
        snapshot = RevisionCandidates.model_validate_json(response.content)
        assert snapshot.sample_id == task.sample_id
        assert snapshot.model_version == run.model_version
        assert snapshot.model_name == "fixture:smile:vision"
        assert len(snapshot.pool.tiles) == 3
        assert snapshot.pool.counts.low_confidence == 3
        replay = client.post(route + "/replay", json={})
        same = CandidateReplay.model_validate_json(replay.content)
        assert same.before == same.after
        preview = client.post(route + "/replay", json={"min_confidence": 0.5})
        assert preview.status_code == 200, preview.text
        change = CandidateReplay.model_validate_json(preview.content)
        assert change.source_digest == snapshot.pool.digest
        assert change.policy.nms_iou_threshold == 0.65
        assert len(change.restored) == 1
        assert change.restored[0].suppression.reason == "low_confidence"
        assert not change.removed
    args = parser().parse_args(["production", "candidates", task.id, revision_id])
    dispatch(db, args)
    assert RevisionCandidates.model_validate_json(capsys.readouterr().out) == snapshot
    assert list_revisions(db, task.id) == before
    assert len(fake.requests) == 4


def test_candidate_replay_rejects_foreign_ids_and_untrusted_policy_fields(
    db: Database, tmp_path: Path
) -> None:
    """A valid task must not confer access to another revision, even in the same project."""
    _, (task, other), _, _ = _seed(db, tmp_path, count=2, min_confidence=0.1)
    (revision,) = list_revisions(db, task.id)
    route = _route(task.id, revision.id)
    with TestClient(create_app(db)) as client:
        wrong = _route(other.id, revision.id)
        assert client.get(wrong).status_code == 404
        assert client.post(wrong + "/replay", json={}).status_code == 404
        for body in (
            {"min_confidence": 1.01},
            {"min_confidence": False},
            {"min_confidence": "0.2"},
            {"tile_size": 1024},
            {"pool": {}},
            {"exclude_internal_edge": 1},
        ):
            assert client.post(route + "/replay", json=body).status_code == 422
        disabled = client.post(route + "/replay", json={"containment_threshold": None})
        assert disabled.status_code == 200
        assert disabled.json()["policy"]["containment_threshold"] is None
        raised = client.post(route + "/replay", json={"min_confidence": 1.0})
        change = CandidateReplay.model_validate_json(raised.content)
        assert len(change.before.kept) == len(change.removed) == 1
        assert change.removed[0].suppression.reason == "low_confidence"
        assert not change.after.kept


def test_both_task_and_file_access_are_checked_each_time(db: Database, tmp_path: Path) -> None:
    """No cached permission bypass for either transport or a missing pool."""
    project, (task,), run, _ = _seed(db, tmp_path)
    route = _route(task.id, run.revision_ids[0])
    run_action(db, "manage_users", {"operation": "create", "user_id": "local"})
    asset = publish(db, AssetRef(asset_id=project.dataset_id, version=project.version_id))
    grant(db, asset, "valid", "query", subject="local")
    grant(db, asset, "valid", "download", subject="unknown")
    with TestClient(create_app(db)) as client:
        assert client.get(route).status_code == 403
        grant(db, asset, "valid", "download", subject="local")
        assert client.get(route).status_code == 200
        headers = {"X-Datakeel-Actor": "unknown"}
        assert client.get(route, headers=headers).status_code == 403
        assert client.post(route + "/replay", headers=headers, json={}).status_code == 403
    args = parser().parse_args(
        ["production", "candidates", task.id, run.revision_ids[0], "--actor", "unknown"]
    )
    with pytest.raises(AuthorizationError):
        dispatch(db, args)


def test_old_or_untiled_history_does_not_claim_empty_evidence(db: Database, tmp_path: Path) -> None:
    """A missing pool cannot be interpreted as evidence of no model detections."""
    _, (task,), run, _ = _seed(db, tmp_path, tiled=False)
    with TestClient(create_app(db)) as client:
        history = client.get(f"/api/production/tasks/{task.id}/workbench").json()
        assert "candidate_pool_status" not in history["revisions"][0]
        assert client.get(_route(task.id, run.revision_ids[0])).status_code == 404


def test_oversized_pools_keep_predictions_but_refuse_partial_replay(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A full prediction can succeed even if its candidate count exceeds the storage bound."""
    monkeypatch.setattr("datakeel.prelabel.replay.MAX_POOL_CANDIDATES", 1)
    _, (task,), run, _ = _seed(db, tmp_path, min_confidence=0.1)
    (revision,) = list_revisions(db, task.id)
    assert revision.candidate_pool_status == "over_limit"
    assert len(revision.annotation.boxes or ()) == 1
    with TestClient(create_app(db)) as client:
        route = _route(task.id, run.revision_ids[0])
        assert client.post(route + "/replay", json={}).status_code == 404


def test_snapshot_cannot_attach_to_a_different_geometry(db: Database, tmp_path: Path) -> None:
    """The image frame and kept objects are verified independently of the pool's digest."""
    _, (task,), run, _ = _seed(db, tmp_path)
    (revision,) = list_revisions(db, task.id)
    with TestClient(create_app(db)) as client:
        result = client.get(_route(task.id, run.revision_ids[0]))
    snapshot = RevisionCandidates.model_validate_json(result.content)
    changed = revision.annotation.model_copy(update={"image_width": 5})
    with pytest.raises(ConflictError):
        RevisionCandidates.bind(revision.model_copy(update={"annotation": changed}), snapshot.pool)


@pytest.mark.parametrize("extra_box", [False, True])
def test_tiled_classification_does_not_advertise_or_require_box_evidence(
    db: Database, tmp_path: Path, *, extra_box: bool
) -> None:
    """Providers may emit an incidental box on an image-level classification request."""
    project, (task,) = seed_cloud_project(db, tmp_path / "images", count=1, kind="classification")
    run_action(db, "register_model", {"model": cloud_model(tiling=_TILES)})

    def answer(_request: httpx.Request) -> httpx.Response:
        objects = (
            '[{"label":"Cat","box":[100,100,400,400],"confidence":0.99}]' if extra_box else "[]"
        )
        content = '{"labels":["Cat"],"labels_confidence":0.98,"objects":' + objects + "}"
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    with use_transport(httpx.MockTransport(answer)):
        details = run_action(
            db, "run_prelabel", {"project_id": project.id, "model_id": "vision", "budget": 100}
        )
    run = PrelabelRun.model_validate(details.root)
    assert run.completed_images == 1, run.failures
    (revision,) = list_revisions(db, task.id)
    assert revision.annotation.labels == ("cat",)
    assert revision.candidate_pool_status is None
