# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Reproduce a small visual trial using only versioned generated originals and a fake provider."""

import json
import math
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
from PIL import Image, ImageOps
from pydantic import ValidationError as ModelError

from datakeel.annotation_qa.hard_examples import select_hard_examples
from datakeel.annotation_qa.region_appearance import appearance_digest, encode_appearance
from datakeel.cli import hard_examples, parser, production, production_regions, production_review
from datakeel.cli.blind_reviews import blind_template
from datakeel.core.data_asset_models import AccessContext
from datakeel.core.errors import AuthorizationError, NotFoundError, ValidationError
from datakeel.core.hard_example_models import (
    HardExampleEvaluation,
    HardExampleReport,
    HardExampleRequest,
    PlannedRegion,
    RegionOrigin,
    RegionPlan,
    RegionSource,
)
from datakeel.core.models import AssetRef
from datakeel.core.production_models import ProductionTask, Project
from datakeel.prelabel import use_transport
from datakeel.storage.database import Database
from datakeel.storage.production_queries import list_revisions
from datakeel.storage.workbench_reads import revision_candidates, task_file
from tests.assets.entry_helpers import grant, publish
from tests.prelabel_support import (
    CREDENTIAL_ENV,
    FIXTURE_CREDENTIAL,
    FakeVision,
    cloud_model,
    seed_cloud_project,
)
from tests.workbench_helpers import run_action

_ACCESS = AccessContext(actor="local", entry="ask", scope="query")
_BOX = (30.0, 8.0, 70.0, 40.0)


def _plan(project: Project, tasks: tuple[ProductionTask, ...]) -> RegionPlan:
    return RegionPlan(
        schema_version="1",
        project_id=project.id,
        confirmed_seed_ids=("r0",),
        budget=1,
        random_seed=59,
        diversity_weight=0.2,
        sources=tuple(
            RegionSource(
                task_id=task.id,
                split="test" if index == 3 else "train",
                source_group=f"clip-{index}",
                duplicate_group=f"dup-{index}",
                regions=(PlannedRegion(region_id=f"r{index}", risk_score=index / 5, box=_BOX),),
            )
            for index, task in enumerate(tasks)
        ),
    )


def _predict(db: Database, project: Project, monkeypatch: pytest.MonkeyPatch) -> FakeVision:
    monkeypatch.setenv(CREDENTIAL_ENV, FIXTURE_CREDENTIAL)
    model = cloud_model(tiling={"tile_size": 80, "overlap": 16, "min_confidence": 0.92})
    run_action(db, "register_model", {"model": model})
    fake = FakeVision()
    with use_transport(httpx.MockTransport(fake)):
        run_action(
            db, "run_prelabel", {"project_id": project.id, "model_id": "vision", "budget": 100}
        )
    return fake


def _trial(
    db: Database, path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[RegionPlan, FakeVision]:
    project, tasks = seed_cloud_project(db, path / "images", orientation=6)
    fake = _predict(db, project, monkeypatch)
    plan = _plan(project, tasks)
    revision = list_revisions(db, tasks[1].id)[0]
    assert not revision.annotation.boxes
    target = plan.sources[1].model_copy(
        update={
            "revision_id": revision.id,
            "regions": (
                PlannedRegion(region_id="r1", risk_score=0.6, candidate_id="cand-00001"),
                PlannedRegion(region_id="r4", risk_score=0.2, box=(1, 2, 3, 4)),
            ),
        }
    )
    return plan.model_copy(update={"sources": (plan.sources[0], target, *plan.sources[2:])}), fake


def test_cli_uses_native_crops_and_recovers_dropped_proposal(
    db: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A manual missed box and a rejected candidate share the same upright RGB encoder."""
    plan, fake = _trial(db, tmp_path, monkeypatch)
    source = plan.sources[1]
    assert source.revision_id
    snapshot, project, file = revision_candidates(db, source.task_id, source.revision_id, _ACCESS)
    path = tmp_path / "plan.json"
    path.write_text(plan.model_dump_json())
    before = list_revisions(db, source.task_id)
    calls = len(fake.requests)
    with use_transport(httpx.MockTransport(fake)):
        production.dispatch(db, parser().parse_args(["production", "regions", str(path)]))
    raw = capsys.readouterr().out
    assert "object_key" not in raw
    assert "data:image" not in raw
    assert str(tmp_path) not in raw
    request = HardExampleRequest.model_validate_json(raw, strict=True)
    assert (request.dataset_id, request.version_id) == (project.dataset_id, project.version_id)
    assert request.encoder_digest == appearance_digest()
    assert (request.budget, request.random_seed, request.diversity_weight) == (1, 59, 0.2)
    seed, proposal, manual, *_ = request.rows
    assert proposal.sample_id == manual.sample_id == file.id
    assert proposal.content_revision == file.sha256
    assert proposal.origin == RegionOrigin(
        task_id=source.task_id,
        box=snapshot.pool.candidates[0].box,
        revision_id=source.revision_id,
        candidate_id="cand-00001",
        pool_digest=snapshot.pool.digest,
    )
    assert manual.origin
    assert manual.origin.revision_id is None
    with (
        Image.open(tmp_path / "images" / "rect-0.png") as original,
        ImageOps.exif_transpose(original) as upright,
    ):
        assert seed.vector == encode_appearance(upright, _BOX)
        assert len(seed.vector) == 177
    report = select_hard_examples(request)
    assert report.eligible_regions == 3
    assert report.eligible_groups == 2
    assert {item.region_id for item in report.exclusions} == {"r0", "r3"}
    assert list_revisions(db, source.task_id) == before
    assert len(fake.requests) == calls


def test_production_request_to_review_with_untrusted_inputs_rechecked(
    db: Database, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Changing only a crop locator must invalidate an already frozen selection."""
    project, tasks = seed_cloud_project(db, tmp_path / "images", orientation=6)
    plan = _plan(project, tasks)
    request = production_regions.prepare_regions(db, plan, _ACCESS)
    inputs, selection, reviews = (tmp_path / item for item in ("inputs", "selection", "reviews"))
    inputs.write_text(request.model_dump_json())

    def run(*args: str | Path) -> str:
        hard_examples.dispatch(parser().parse_args(["hard-examples", *map(str, args)]))
        return capsys.readouterr().out

    selection.write_text(run("select", inputs, "--json"))
    report = HardExampleReport.model_validate_json(selection.read_bytes())
    assert report == select_hard_examples(request)
    template = json.loads(run("template", inputs, selection))
    for row in template["rows"]:
        assert "origin" not in row
        assert "risk_score" not in row
        assert "strategy" not in row
        row.update(error_id="instance", review_ms=1200, cost_nanos=1000)
    reviews.write_text(json.dumps(template))
    results = HardExampleEvaluation.model_validate_json(
        run("evaluate", inputs, selection, reviews, "--json")
    )
    assert all(item.independent_errors == 1 for item in results.strategies)
    edited = json.loads(inputs.read_bytes())
    edited["rows"][0]["origin"]["box"][0] += 1
    inputs.write_text(json.dumps(edited))
    with pytest.raises(SystemExit) as exc:
        run("template", inputs, selection)
    assert exc.value.code == 2
    assert not capsys.readouterr().out


def test_plan_cannot_borrow_other_tasks_proposals(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refuse both foreign and missing proposals as well as an inconsistent display frame."""
    plan, _ = _trial(db, tmp_path, monkeypatch)
    target = plan.sources[1]
    other = list_revisions(db, plan.sources[0].task_id)[0]
    with pytest.raises(NotFoundError):
        production_regions.prepare_regions(
            db,
            plan.model_copy(
                update={
                    "sources": (
                        plan.sources[0],
                        target.model_copy(update={"revision_id": other.id}),
                    )
                }
            ),
            _ACCESS,
        )
    with pytest.raises(ValidationError, match="unknown_region_candidate"):
        production_regions.prepare_regions(
            db,
            RegionPlan.model_validate_json(
                plan.model_dump_json().replace("cand-00001", "cand-99999")
            ),
            _ACCESS,
        )
    monkeypatch.setattr(
        production_regions, "_original", Mock(return_value=Image.new("RGB", (80, 80)))
    )
    with pytest.raises(ValidationError, match="geometry_changed"):
        production_regions.prepare_regions(db, plan, _ACCESS)


def test_manual_source_permissions_and_integrity(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both grants and exact bytes are required even for the initial manual seed."""
    project, tasks = seed_cloud_project(db, tmp_path / "images", count=1)
    plan = _plan(project, tasks)
    run_action(db, "manage_users", {"operation": "create", "user_id": "local"})
    asset = publish(db, AssetRef(asset_id=project.dataset_id, version=project.version_id))
    grant(db, asset, "valid", "query", subject="local")
    with pytest.raises(AuthorizationError):
        production_regions.prepare_regions(db, plan, _ACCESS)
    grant(db, asset, "valid", "download", subject="local")
    _, file = task_file(db, tasks[0].id, _ACCESS)
    with pytest.raises(ValidationError, match="version_mismatch"):
        production_regions.prepare_regions(
            db, plan.model_copy(update={"project_id": "other"}), _ACCESS
        )
    with monkeypatch.context() as patch:
        corrupted = file.model_copy(update={"sha256": "0" * 64})
        patch.setattr(production_regions, "task_file", Mock(return_value=(project, corrupted)))
        with pytest.raises(ValidationError, match="content_changed"):
            production_regions.prepare_regions(db, plan, _ACCESS)
        oversized = file.model_copy(update={"size": 2**30})
        patch.setattr(production_regions, "task_file", Mock(return_value=(project, oversized)))
        with pytest.raises(ValidationError, match="size_limit"):
            production_regions.prepare_regions(db, plan, _ACCESS)
    monkeypatch.setattr(production_regions, "MAX_SOURCE_PIXELS", 1)
    with pytest.raises(ValidationError, match="still_image"):
        production_regions.prepare_regions(db, plan, _ACCESS)


def test_regions_cli_reports_no_partial_pixels_or_raw_inputs(
    db: Database, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Malformed or missing files and out-of-image regions fail without producing a request."""
    project, tasks = seed_cloud_project(db, tmp_path / "images", count=2)
    path = tmp_path / "private-input"
    payload = json.loads(_plan(project, tasks).model_dump_json())
    payload["sources"][-1]["regions"][0]["box"] = [0, 0, 1024, 1024]
    for text in (None, '{"private-input":0,"private-input":1}', json.dumps(payload)):
        if text:
            path.write_text(text)
        with pytest.raises(SystemExit) as exc:
            production_regions.read_regions(db, path, "local")
        assert exc.value.code == 2
        output = capsys.readouterr()
        assert not output.out
        assert "private-input" not in output.err


def test_plan_and_origin_require_unique_regions_and_unambiguous_sources() -> None:
    """Reject ambiguous identity and crop records before any I/O."""
    region = PlannedRegion(region_id="r0", risk_score=0.9, box=_BOX)
    source = RegionSource(
        task_id="t1", split="train", source_group="g", duplicate_group="d", regions=(region,)
    )
    with pytest.raises(ModelError, match="box_or_candidate"):
        PlannedRegion.model_validate({**region.model_dump(), "candidate_id": "cand-00001"})
    with pytest.raises(ModelError, match="revision_mismatch"):
        RegionSource.model_validate({**source.model_dump(), "revision_id": "revision"})
    with pytest.raises(ModelError, match="invalid_region_origin"):
        RegionOrigin(task_id="t1", box=_BOX, pool_digest="a" * 64)
    with pytest.raises(ModelError, match="invalid_region_plan"):
        RegionPlan(
            schema_version="1",
            project_id="p",
            confirmed_seed_ids=("r0",),
            budget=1,
            sources=(source, source),
        )


def test_review_pack_includes_only_verified_blind_union(
    db: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Resolve the JPEGs in the same order as the blind form, discarding image metadata."""
    plan, fake = _trial(db, tmp_path, monkeypatch)
    calls = len(fake.requests)
    path = tmp_path / "plan.json"
    path.write_text(plan.model_dump_json())
    request = production_regions.prepare_regions(db, plan, _ACCESS)
    report = select_hard_examples(request)
    template, region_order = blind_template(report)
    frozen = tmp_path / "selection.json"
    frozen.write_text(report.model_dump_json())
    output = tmp_path / "trial.html"
    capture = Mock(wraps=production_review.render_review)
    monkeypatch.setattr(production_review, "render_review", capture)
    args = parser().parse_args(
        ["production", "review-pack", str(path), str(frozen), "--output", str(output)]
    )
    with use_transport(httpx.MockTransport(fake)):
        production.dispatch(db, args)
    receipt = production_review.ReviewPackReceipt.model_validate_json(capsys.readouterr().out)
    assert receipt.selection_digest == report.selection_digest
    content = output.read_bytes()
    assert receipt.sha256 == sha256(content).hexdigest()
    assert receipt.size == len(content)
    assert receipt.regions == len(template.rows)
    assert output.stat().st_mode & 0o077 == 0
    assert len(fake.requests) == calls
    assert capture.call_args.args[0] == template
    rows = {row.region_id: row for row in request.rows}
    for region_id, raw in zip(region_order, capture.call_args.args[1], strict=True):
        origin = rows[region_id].origin
        assert origin
        x1, y1, x2, y2 = origin.box
        with Image.open(BytesIO(raw)) as image:
            assert image.format == "JPEG"
            assert not image.getexif()
            assert image.size == (math.ceil(x2) - math.floor(x1), math.ceil(y2) - math.floor(y1))
    with pytest.raises(SystemExit) as exc:
        production.dispatch(db, args)
    assert exc.value.code == 2
    assert output.read_bytes() == content
    assert not capsys.readouterr().out


def test_pack_refuses_drift_revocation_or_excess_data_without_writing(
    db: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A replayed file cannot replace live permissions or authorize different input pixels."""
    project, tasks = seed_cloud_project(db, tmp_path / "images", count=3)
    plan = _plan(project, tasks)
    request = production_regions.prepare_regions(db, plan, _ACCESS)
    path, frozen, output = (
        tmp_path / name for name in ("plan.json", "selection.json", "review.html")
    )
    path.write_text(plan.model_dump_json())
    frozen.write_text(select_hard_examples(request).model_dump_json())

    def refused(reason: str, target: Path = output) -> None:
        with pytest.raises(SystemExit) as exc:
            production_review.write_review_pack(db, path, frozen, target, "local")
        assert exc.value.code == 2
        captured = capsys.readouterr()
        assert not captured.out
        assert reason in captured.err
        assert not target.exists()

    refused("requires_html", tmp_path / "review.txt")
    with monkeypatch.context() as patch:
        patch.setattr(production_review, "_MAX_JPEG_BYTES", 1)
        refused("image_limit")
    path.write_text(plan.model_copy(update={"random_seed": 14}).model_dump_json())
    refused("selection_mismatch")
    path.write_text(plan.model_dump_json())
    run_action(db, "manage_users", {"operation": "create", "user_id": "local"})
    asset = publish(db, AssetRef(asset_id=project.dataset_id, version=project.version_id))
    grant(db, asset, "valid", "query", subject="local")
    refused("AuthorizationError")


def test_opt_in_alignment_pins_experiment_and_preserves_original_review_pixels(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The ranking may move. Unchanged reviewers still receive the exact unshifted crop."""
    project, tasks = seed_cloud_project(db, tmp_path / "images", count=2, orientation=6)
    base = _plan(project, tasks)
    aligned = base.model_copy(update={"align_edges": True})
    with pytest.raises(ModelError):
        RegionPlan.model_validate({**base.model_dump(), "align_edges": "yes"})
    capture = Mock(wraps=production_review.render_review)
    monkeypatch.setattr(production_review, "render_review", capture)
    for name, plan in (("off", base), ("on", aligned)):
        req = production_regions.prepare_regions(db, plan, _ACCESS)
        assert req.encoder_digest == appearance_digest(align_edges=plan.align_edges)
        path = tmp_path / f"{name}.json"
        path.write_text(plan.model_dump_json())
        frozen = tmp_path / f"{name}-selection.json"
        frozen.write_text(select_hard_examples(req).model_dump_json())
        production_review.write_review_pack(db, path, frozen, tmp_path / f"{name}.html", "local")
    assert capture.call_args_list[0].args[1] == capture.call_args_list[1].args[1]
    assert (
        capture.call_args_list[0].args[0].selection_digest
        != capture.call_args_list[1].args[0].selection_digest
    )
    with pytest.raises(SystemExit) as exc:
        production_review.write_review_pack(
            db,
            tmp_path / "on.json",
            tmp_path / "off-selection.json",
            tmp_path / "mismatch.html",
            "local",
        )
    assert exc.value.code == 2
    assert not (tmp_path / "mismatch.html").exists()
