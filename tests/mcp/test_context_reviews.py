# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Check the dataset handoff against imported revisions and signed inspection decisions."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from datakeel.actions.models import ApprovalDecision, ExecuteRequest
from datakeel.actions.service import approve_plan, execute_plan, prepare_action
from datakeel.core.annotation_models import AnnotationBatch, AnnotationRecord, AnnotationSpan
from datakeel.core.annotation_sampling import AnnotationImportRequest, SamplingRequest
from datakeel.core.models import JsonDocument, utcnow
from datakeel.dataset_store.dataset_service import list_versions
from datakeel.harness.annotation_cases import seed_annotation_qa_demo
from datakeel.mcp.context_models import ReviewFacts, ReworkFacts
from datakeel.mcp.dataset_context import dataset_context, review_facts
from datakeel.mcp.options import GatewayOptions
from datakeel.storage.annotation_sampling import create_sampling_plan
from datakeel.storage.annotation_store import get_annotation_quality, import_annotations

if TYPE_CHECKING:
    from pathlib import Path

    from datakeel.datasets.views import DatasetView
    from datakeel.harness.annotation_cases import AnnotationDemoSummary
    from datakeel.storage.database import Database

_READ_ONLY = GatewayOptions(profile="readonly")


def test_rework_does_not_inherit_the_original_rejection(db: Database, tmp_path: Path) -> None:
    """The demo repairs 19 findings, introduces one, and leaves the new batch uninspected."""
    demo = seed_annotation_qa_demo(db, tmp_path)
    history = get_annotation_quality(db, demo.dataset_id, demo.version_id)
    (old,) = history.inspections
    assert old.batch_id == demo.initial_batch_id
    assert not old.accepted

    context = dataset_context(db, demo.dataset_id, _READ_ONLY)
    assert context.version_id == demo.version_id
    assert context.review == ReviewFacts(
        status="not_inspected",
        batch_id=demo.reworked_batch_id,
        suspected_findings=1,
        rework=ReworkFacts(
            previous_batch_id=demo.initial_batch_id,
            corrected=19,
            introduced=1,
            remaining=0,
            unassessed=0,
        ),
    )
    assert context.next_reads[:2] == ("annotation_quality", "annotation_precedents")
    assert "inspection_missing" in context.gaps
    assert {"inspection_rejected", "unassessed_findings"}.isdisjoint(context.gaps)
    assert old.id not in context.model_dump_json()
    assert get_annotation_quality(db, demo.dataset_id, demo.version_id) == history


def test_review_requires_matching_dataset_and_version_even_when_batch_ids_match(
    db: Database, tmp_path: Path
) -> None:
    """A colliding batch ID is insufficient evidence for either the report or the decision."""
    demo = seed_annotation_qa_demo(db, tmp_path)
    history = get_annotation_quality(db, demo.dataset_id, demo.version_id)
    (inspection,) = history.inspections
    for key in ("dataset_id", "version_id"):
        misplaced = history.model_copy(update={key: "different"})
        assert review_facts(misplaced) == ReviewFacts(status="ambiguous")
        unrelated = inspection.model_copy(update={"batch_id": demo.reworked_batch_id, key: "other"})
        mixed = history.model_copy(update={"inspections": (unrelated,)})
        assert review_facts(mixed).status == "not_inspected"


def _inspect(db: Database, demo: AnnotationDemoSummary, *, defects: int) -> None:
    sample = create_sampling_plan(
        db,
        demo.dataset_id,
        SamplingRequest(
            batch_id=demo.reworked_batch_id,
            method="ratio",
            ratio=0.25,
            acceptance_number=0,
            seed=defects,
        ),
    )
    params = JsonDocument(
        {
            "dataset_id": demo.dataset_id,
            "version_id": demo.version_id,
            "batch_id": sample.batch_id,
            "sampling_id": sample.id,
            "checks": [
                {
                    "sample_id": sample_id,
                    "defective": index < defects,
                    "reason": "Private reviewer note" if index < defects else "",
                }
                for index, sample_id in enumerate(sample.sample_ids)
            ],
        }
    )
    plan = prepare_action(db, "annotation_acceptance", params)
    approve_plan(db, plan.id, ApprovalDecision(approve=True, plan_digest=plan.plan_digest))
    run = execute_plan(db, plan.id, ExecuteRequest(plan_digest=plan.plan_digest))
    assert run.status == "SUCCEEDED"


def test_latest_signed_inspection_replaces_the_earlier_decision(
    db: Database, tmp_path: Path
) -> None:
    """Decisions can change independently of the count of automated suspicions."""
    demo = seed_annotation_qa_demo(db, tmp_path)
    _inspect(db, demo, defects=1)
    rejected = dataset_context(db, demo.dataset_id, _READ_ONLY)
    assert rejected.review.status == "rejected"
    assert (rejected.review.inspected, rejected.review.defective) == (6, 1)
    assert "inspection_rejected" in rejected.gaps
    assert "inspection_missing" not in rejected.gaps
    assert "Private reviewer note" not in rejected.model_dump_json()

    _inspect(db, demo, defects=0)
    accepted = dataset_context(db, demo.dataset_id, _READ_ONLY)
    latest, previous, _ = get_annotation_quality(db, demo.dataset_id, demo.version_id).inspections
    assert rejected.review.inspection_id == previous.id
    assert accepted.review.inspection_id == latest.id
    assert accepted.review.status == "accepted"
    assert (accepted.review.inspected, accepted.review.defective) == (6, 0)
    assert accepted.review.suspected_findings == 1
    assert {"inspection_rejected", "inspection_missing"}.isdisjoint(accepted.gaps)
    assert accepted.evidence_digest != rejected.evidence_digest


def test_new_version_does_not_inherit_a_signed_acceptance(db: Database, tmp_path: Path) -> None:
    """A fresh snapshot must have its own review even when it retains the same files."""
    demo = seed_annotation_qa_demo(db, tmp_path)
    _inspect(db, demo, defects=0)
    plan = prepare_action(
        db,
        "create_version_from_selection",
        JsonDocument(
            {"selection": {"dataset_id": demo.dataset_id, "version_ids": [demo.version_id]}}
        ),
    )
    run = execute_plan(db, plan.id, ExecuteRequest(plan_digest=plan.plan_digest))
    assert run.receipt is not None
    version = next(item for item in run.receipt.outputs if item.asset_type == "version")
    context = dataset_context(db, demo.dataset_id, _READ_ONLY)
    assert context.version_id == version.asset_id != demo.version_id
    assert context.review == ReviewFacts(status="no_batch")
    assert "no_annotation_batch" in context.gaps


@pytest.mark.parametrize("tied", ["batches", "inspections"])
def test_tied_reviews_never_guess_a_verdict(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tied: str
) -> None:
    """Database tie ordering cannot reliably identify either the batch or its decision."""
    if tied == "batches":
        batch_time = utcnow()
        monkeypatch.setattr("datakeel.storage.annotation_store.utcnow", lambda: batch_time)
    demo = seed_annotation_qa_demo(db, tmp_path)
    if tied == "inspections":
        inspected_at = utcnow()
        monkeypatch.setattr("datakeel.storage.annotation_actions.utcnow", lambda: inspected_at)
        _inspect(db, demo, defects=1)
        _inspect(db, demo, defects=0)

    context = dataset_context(db, demo.dataset_id, _READ_ONLY)
    assert context.review.status == "ambiguous"
    if tied == "inspections":
        assert context.review.batch_id == demo.reworked_batch_id
        assert context.review.suspected_findings == 1
    else:
        assert context.review.batch_id is None
    assert dataset_context(db, demo.dataset_id, _READ_ONLY) == context
    assert context.review.inspection_id is None
    assert context.review.defective is None
    assert "ambiguous_review" in context.gaps
    assert {"inspection_rejected", "inspection_missing"}.isdisjoint(context.gaps)


def test_missing_reviews_are_unassessed_instead_of_corrected(
    db: Database, dataset: DatasetView
) -> None:
    """Dropping a review can leave zero current suspicions while the old one is unresolved."""
    (version,) = list_versions(db, dataset.id)
    original = AnnotationRecord(
        sample_id=version.manifest[0].id,
        annotator_id="first",
        spans=(AnnotationSpan(category="name", start=-1, end=3),),
    )
    before = import_annotations(
        db,
        dataset.id,
        AnnotationImportRequest(
            version_id=version.id,
            batch=AnnotationBatch(annotations=(original,)),
            idempotency_key="first",
        ),
    )
    replacement = AnnotationRecord(sample_id=original.sample_id, annotator_id="second", spans=())
    import_annotations(
        db,
        dataset.id,
        AnnotationImportRequest(
            version_id=version.id,
            batch=AnnotationBatch(annotations=(replacement,)),
            idempotency_key="replacement",
            rework_of=before.id,
        ),
    )
    context = dataset_context(db, dataset.id, _READ_ONLY)
    assert context.review.suspected_findings == 0
    assert context.review.rework is not None
    assert (context.review.rework.unassessed, context.review.rework.corrected) == (1, 0)
    assert "unassessed_findings" in context.gaps
