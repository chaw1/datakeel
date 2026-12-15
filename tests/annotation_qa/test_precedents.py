# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise precedent attribution with measured findings and controlled inspection records."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from datakeel.annotation_qa import compare_rework, evaluate_annotations
from datakeel.annotation_qa.precedents import annotation_precedents
from datakeel.annotation_qa.precedents_rules import changed_field, rule_field
from datakeel.core.annotation_models import (
    AnnotationBatch,
    AnnotationBox,
    AnnotationPoint,
    AnnotationPolygon,
    AnnotationRecord,
    AnnotationSpan,
    NearDuplicatePair,
)
from datakeel.core.annotation_precedents import (
    AnnotationPrecedents,
    AnnotationPrecedentsParams,
    InspectionCounts,
    ReviewWindow,
)
from datakeel.core.annotation_sampling import (
    AnnotationQualityOverview,
    AnnotationQualityReport,
    InspectionCheck,
    SamplingInspection,
)

_BASE = datetime(2026, 1, 1, tzinfo=UTC)
_PARAMS = AnnotationPrecedentsParams(dataset_id="dataset", version_id="v1")


def _record(sample: str, *, invalid: bool = True) -> AnnotationRecord:
    return AnnotationRecord(
        sample_id=sample,
        annotator_id="private-annotator",
        spans=(AnnotationSpan(category="private-category", start=-1 if invalid else 0, end=8),),
        text_length=10,
        attributes={"note": "private-note"},
    )


def _batch(*records: AnnotationRecord) -> AnnotationBatch:
    return AnnotationBatch(annotations=records)


def _history(
    batches: dict[str, AnnotationBatch], inspections: tuple[SamplingInspection, ...] = ()
) -> AnnotationQualityOverview:
    reports = [
        AnnotationQualityReport(
            id=identity,
            dataset_id="dataset",
            version_id="v1",
            name="private-name",
            batch_digest="private-digest",
            sample_count=len({item.sample_id for item in batch.annotations}),
            annotation_count=len(batch.annotations),
            result=evaluate_annotations(batch),
            rework_of="original" if identity == "repair" else None,
            comparison=compare_rework(batches["original"], batch) if identity == "repair" else None,
            created_at=_BASE + timedelta(hours=index),
        )
        for index, (identity, batch) in enumerate(batches.items())
    ]
    return AnnotationQualityOverview(
        dataset_id="dataset",
        version_id="v1",
        latest=reports[-1] if reports else None,
        batches=tuple(reversed(reports)),
        inspections=inspections,
    )


def _inspection(
    sample: str, *, defective: bool, minutes: int = 10, batch_id: str = "original"
) -> SamplingInspection:
    return SamplingInspection(
        id=f"check-{sample}-{minutes}",
        action_plan_id="plan",
        sampling_id="sample-plan",
        batch_id=batch_id,
        dataset_id="dataset",
        version_id="v1",
        accepted=True,
        defective_count=int(defective),
        acceptance_number=1,
        checks=(InspectionCheck(sample_id=sample, defective=defective, reason="private-reason"),),
        actor="private-actor",
        created_at=_BASE + timedelta(minutes=minutes),
    )


def _history_batches() -> dict[str, AnnotationBatch]:
    return {
        "original": _batch(_record("previous")),
        "repair": _batch(_record("previous", invalid=False)),
        "current": _batch(_record("different")),
    }


@pytest.mark.parametrize("limit", [0, 6, True, 1.0, "1"])
def test_queries_require_small_integer_limits(limit: object) -> None:
    """Reject oversized or coerced limits before accessing storage."""
    with pytest.raises(ValidationError):
        AnnotationPrecedentsParams.model_validate({"dataset_id": "dataset", "limit": limit})


def test_prior_rework_uses_the_unit_verdict_even_when_the_batch_passed() -> None:
    """A passing batch can contain a defective sample. No reviewer content is exposed."""
    batches = _history_batches()
    inspection = _inspection("previous", defective=True)
    overview = _history(batches, (inspection,))
    answer = annotation_precedents(overview, batches, _PARAMS)
    assert answer.status == "matched"
    assert answer.batch_id == "current"
    assert not answer.automatic_application
    assert (answer.finding_count, answer.match_count) == (1, 1)
    (match,) = answer.matches
    assert match.sample_id == "different"
    assert match.previous_sample_id == "previous"
    assert match.previous_batch_id == "original"
    assert match.reworked_batch_id == "repair"
    assert match.timing == "prior_rework"
    assert match.code == "invalid_span"
    assert match.changed_fields == ("spans",)
    assert match.finding_id == overview.batches[0].result.findings[0].finding_id
    assert match.previous_finding_id == overview.batches[-1].result.findings[0].finding_id
    assert match.inspection_ids == (inspection.id,)
    assert match.inspection_status == "defective"
    assert match.inspection_scope == "previous_sample_only"
    assert "text" in match.advice
    assert "文本" in match.advice_zh
    assert "private-" not in answer.model_dump_json()
    assert AnnotationPrecedents.model_validate_json(answer.model_dump_json()) == answer


def test_same_rework_is_distinct_from_a_later_task_and_an_uninspected_rule() -> None:
    """The repair itself may introduce a similar issue without an inspection of either unit."""
    batches = {
        "original": _batch(_record("a"), _record("b", invalid=False)),
        "repair": _batch(_record("a", invalid=False), _record("b")),
    }
    answer = annotation_precedents(_history(batches), batches, _PARAMS)
    (match,) = answer.matches
    assert match.timing == "same_rework"
    assert match.inspection_status == "not_inspected"
    assert match.inspection_ids == ()
    assert match.inspection_counts.not_inspected == 1
    query = _PARAMS.model_copy(update={"code": "invalid_bbox"})
    other = annotation_precedents(_history(batches), batches, query)
    assert other.status == "no_findings"
    assert other.finding_count == 0


def test_conflicting_inspections_keep_both_verdicts_before_the_repair() -> None:
    """Retain the first positive and negative evidence independently of query order."""
    batches = _history_batches()
    inspections = (
        _inspection("previous", defective=False, minutes=25),
        _inspection("previous", defective=True, minutes=30),
        _inspection("previous", defective=True, minutes=15),
    )
    answer = annotation_precedents(_history(batches, inspections), batches, _PARAMS)
    (match,) = answer.matches
    assert match.inspection_status == "conflicting"
    assert match.inspection_ids == (inspections[2].id, inspections[0].id)
    assert answer.conflicting_codes == ("invalid_span",)
    assert match.inspection_counts.conflicting == 1


def test_limit_never_removes_contrary_findings_and_excludes_the_target_sample() -> None:
    """Count prior sample pairs once, even with multiple annotators or multiple defects."""
    samples = ("a", "b", "c", "d", "e")
    extra = _record("a").model_copy(update={"annotator_id": "additional"})
    batches = {
        "original": _batch(*(_record(s) for s in samples), extra),
        "repair": _batch(
            *(_record(s, invalid=False) for s in samples),
            _record("a", invalid=False).model_copy(update={"annotator_id": "additional"}),
        ),
        "current": _batch(_record("e"), _record("new")),
    }
    inspections = (
        _inspection("a", defective=True),
        _inspection("b", defective=False),
        _inspection("c", defective=True),
        _inspection("c", defective=False, minutes=20),
        _inspection("e", defective=True),
    )
    query = AnnotationPrecedentsParams(dataset_id="dataset", code="invalid_span", limit=1)
    answer = annotation_precedents(_history(batches, inspections), batches, query)
    assert (answer.finding_count, answer.match_count, answer.truncated) == (2, 2, True)
    (match,) = answer.matches
    assert match.sample_id == "e"
    assert match.previous_sample_id == "a"
    assert match.inspection_counts == InspectionCounts(
        defective=1, not_defective=1, conflicting=1, not_inspected=1
    )
    assert answer.counterexample_codes == answer.conflicting_codes == ("invalid_span",)


def test_earlier_nondefective_check_is_a_counterexample_and_late_checks_do_not_leak() -> None:
    """Checks outside the exact dataset, version, batch, sample and time interval have no vote."""
    batches = _history_batches()
    observed = _inspection("previous", defective=False)
    mismatch = _inspection("previous", defective=True, minutes=11)
    inspections = (
        observed,
        mismatch.model_copy(update={"dataset_id": "elsewhere"}),
        mismatch.model_copy(update={"version_id": "other"}),
        _inspection("previous", defective=True, batch_id="current", minutes=145),
        _inspection("different", defective=True),
        *(_inspection("previous", defective=True, minutes=t) for t in (-1, 0, 60, 61, 155)),
    )
    answer = annotation_precedents(_history(batches, inspections), batches, _PARAMS)
    (match,) = answer.matches
    assert match.inspection_ids == (observed.id,)
    assert match.inspection_status == "not_defective"
    assert answer.counterexample_codes == ("invalid_span",)
    assert not answer.conflicting_codes


def test_same_sample_cannot_be_its_own_precedent() -> None:
    """A recurrence on the original sample has no independent example."""
    batches = _history_batches()
    batches["current"] = batches["original"]
    assert annotation_precedents(_history(batches), batches, _PARAMS).status == "no_match"


def test_no_history_scope_mismatch_and_tied_batches_return_no_precedents() -> None:
    """A newer report or ambiguous version cannot silently dictate an older review."""
    empty = _history({})
    assert annotation_precedents(empty, {}, _PARAMS).status == "no_batch"
    absent = empty.model_copy(update={"version_id": None})
    assert annotation_precedents(absent, {}, _PARAMS).status == "no_version"
    batches = _history_batches()
    history = _history(batches)
    current, after, before = history.batches
    tied = after.model_copy(update={"created_at": current.created_at})
    for update in (
        {"version_id": "other"},
        {"dataset_id": "another"},
        {"latest": after},
        {"latest": None},
        {"batches": (current, tied, before)},
        {"batches": (current, before, before)},
    ):
        result = annotation_precedents(history.model_copy(update=update), batches, _PARAMS)
        assert result.status == "ambiguous"
        assert result.batch_id is None
        assert result.matches == ()


@pytest.mark.parametrize("omitted", ["original", "repair", "current"])
def test_missing_frozen_inputs_mark_history_incomplete(omitted: str) -> None:
    """A legacy, unavailable or out-of-window batch is never inferred from counters."""
    batches = _history_batches()
    history = _history(batches)
    del batches[omitted]
    answer = annotation_precedents(history, batches, _PARAMS)
    assert answer.status == "no_match"
    assert answer.history_truncated


def test_incompatible_policy_and_inverted_rework_chronology_are_rejected() -> None:
    """Both members of a rework pair must have the target policy and a strict time order."""
    batches = _history_batches()
    history = _history(batches)
    current, after, before = history.batches
    for key, batch in batches.items():
        drift = {**batches, key: batch.model_copy(update={"label_mode": "multi"})}
        assert annotation_precedents(history, drift, _PARAMS).matches == ()
    for wrong in (
        before.model_copy(update={"created_at": after.created_at}),
        before.model_copy(update={"version_id": "old"}),
        before.model_copy(update={"dataset_id": "other"}),
    ):
        mixed = history.model_copy(update={"batches": (current, after, wrong)})
        assert annotation_precedents(mixed, batches, _PARAMS).matches == ()


def test_deleting_a_review_or_leaving_another_invalid_span_is_not_a_repair() -> None:
    """An unassessed or still-present rule cannot be used even when one item disappeared."""
    one = _record("old")
    two = one.model_copy(update={"spans": (one.spans or ()) * 2})
    batches = {
        "original": _batch(two),
        "repair": _batch(one),
        "current": _batch(_record("target")),
    }
    assert annotation_precedents(_history(batches), batches, _PARAMS).matches == ()
    batches["repair"] = _batch(_record("replacement", invalid=False))
    assert annotation_precedents(_history(batches), batches, _PARAMS).matches == ()


def _votes(sample: str, *labels: str) -> tuple[AnnotationRecord, ...]:
    return tuple(
        AnnotationRecord(sample_id=sample, annotator_id=str(i), labels=(label,))
        for i, label in enumerate(labels)
    )


def test_changed_majority_cannot_credit_an_unchanged_minority_record() -> None:
    """Changing only other reviewers or attributes can remove a flag without a label edit."""
    old = _votes("old", "yes", "yes", "no")
    metadata_only = old[2].model_copy(update={"attributes": {"note": "changed"}})
    batches = {
        "original": _batch(*old),
        "repair": _batch(*_votes("old", "no", "no"), metadata_only),
        "current": _batch(*_votes("new", "yes", "no", "no")),
    }
    history = _history(batches)
    comparison = history.batches[1].comparison
    assert comparison is not None
    assert comparison.corrected_count == 1
    assert annotation_precedents(history, batches, _PARAMS).matches == ()
    batches["repair"] = _batch(*_votes("old", "yes", "yes", "yes"))
    (match,) = annotation_precedents(_history(batches), batches, _PARAMS).matches
    assert match.changed_fields == ("labels",)


def test_multiple_codes_retain_counterexamples_even_when_hidden_by_limit() -> None:
    """Filter current findings only, with independent prior shape and span evidence."""
    box = AnnotationBox(category="private-boat", x1=1, y1=1, x2=0, y2=2)
    bad = _record("box", invalid=False).model_copy(update={"boxes": (box,)})
    fixed = bad.model_copy(update={"boxes": (box.model_copy(update={"x2": 3}),)})
    batches = {
        "original": _batch(bad, _record("span")),
        "repair": _batch(fixed, _record("span", invalid=False)),
        "current": _batch(bad.model_copy(update={"sample_id": "first"}), _record("second")),
    }
    history = _history(batches, (_inspection("span", defective=False),))
    answer = annotation_precedents(history, batches, _PARAMS.model_copy(update={"limit": 1}))
    (match,) = answer.matches
    assert match.code == "invalid_bbox"
    assert match.changed_fields == ("boxes",)
    assert answer.counterexample_codes == ("invalid_span",)
    assert answer.truncated
    spans = annotation_precedents(
        history, batches, _PARAMS.model_copy(update={"code": "invalid_span"})
    )
    assert spans.finding_count == spans.match_count == 1
    assert spans.matches[0].inspection_status == "not_defective"


def _rectangle(width: int) -> AnnotationPolygon:
    return AnnotationPolygon(
        category="private-area",
        points=tuple(
            AnnotationPoint(x=x, y=y) for x, y in ((0, 0), (width, 0), (width, 40), (0, 40))
        ),
    )


def test_polygon_repairs_do_not_match_box_containment_even_with_the_same_code() -> None:
    """Match on the object family as well as on the shared containment rule."""
    nested = AnnotationRecord(
        sample_id="a", annotator_id="r", polygons=(_rectangle(40), _rectangle(60))
    )
    repaired = nested.model_copy(update={"polygons": (_rectangle(60),)})
    boxes = AnnotationRecord(
        sample_id="b",
        annotator_id="r",
        boxes=tuple(AnnotationBox(category="area", x1=0, y1=0, x2=w, y2=40) for w in (40, 60)),
    )
    batches = {
        "original": _batch(nested),
        "repair": _batch(repaired),
        "current": _batch(boxes, nested.model_copy(update={"sample_id": "c"})),
    }
    answer = annotation_precedents(_history(batches), batches, _PARAMS)
    assert (answer.finding_count, answer.match_count) == (2, 1)
    (match,) = answer.matches
    assert match.code == "inside_larger_same_label"
    assert match.sample_id == "c"
    assert match.changed_fields == ("polygons",)
    assert "private-area" not in answer.model_dump_json()
    assert not changed_field(nested, boxes, match.code, "polygons")


def test_category_rule_requires_category_change_without_relying_on_object_order() -> None:
    """A change to an attribute, order or geometry is insufficient for a category rule."""
    first = AnnotationBox(category="first", x1=0, y1=0, x2=1, y2=1)
    second = first.model_copy(update={"category": "second", "x2": 2})
    span = AnnotationSpan(category="first", start=0, end=1)
    left = AnnotationRecord(sample_id="a", annotator_id="r", boxes=(first, second), spans=(span,))
    reordered = left.model_copy(
        update={
            "boxes": (second, first.model_copy(update={"attributes": {"private": True}})),
            "spans": (span.model_copy(update={"end": 3}),),
        }
    )
    assert not changed_field(left, reordered, "bbox_category_minority", "boxes")
    assert not changed_field(left, reordered, "span_category_minority", "spans")
    assert not changed_field(left, reordered, "duplicate_bbox", "boxes")
    assert changed_field(left, reordered, "span_boundary_minority", "spans")
    removed = left.model_copy(update={"boxes": None, "spans": None})
    assert not changed_field(left, removed, "bbox_missing", "boxes")
    assert not changed_field(left, removed, "span_missing", "spans")
    assert not changed_field(left, left, "invalid_span", "spans")
    assert not changed_field(left, left, "invalid_bbox", "boxes")


def test_rare_category_uses_field_specific_evidence_and_omits_pair_rules() -> None:
    """No private category text or related-sample decisions are needed for rule selection."""
    candidates = _batch(
        *(
            AnnotationRecord(
                sample_id=str(i),
                annotator_id="r",
                labels=("private" if i == 0 else "common",),
                boxes=(AnnotationBox(category="box", x1=0, y1=0, x2=1, y2=2),),
            )
            for i in range(50)
        )
    )
    panel = candidates.model_copy(
        update={"near_duplicates": (NearDuplicatePair(sample_id="0", other_sample_id="1"),)}
    )
    by_code = {item.code: item for item in evaluate_annotations(panel).findings}
    assert rule_field(by_code["rare_category"]) == "labels"
    assert rule_field(by_code["near_duplicate_conflict"]) is None


def test_old_finding_must_still_be_traceable_to_its_original_report() -> None:
    """A detached comparison cannot introduce a prior case without a frozen source finding."""
    batches = _history_batches()
    history = _history(batches)
    current, after, before = history.batches
    detached = before.model_copy(update={"result": after.result})
    mixed = history.model_copy(update={"batches": (current, after, detached)})
    assert annotation_precedents(mixed, batches, _PARAMS).matches == ()


def test_duplicated_rework_branches_count_the_same_original_unit_once() -> None:
    """Two repairs of the same original sample must not double its influence."""
    batches = _history_batches()
    history = _history(batches, (_inspection("previous", defective=True),))
    current, after, before = history.batches
    alternative = after.model_copy(
        update={"id": "alternative", "created_at": _BASE + timedelta(minutes=45)}
    )
    inputs = {**batches, alternative.id: batches[after.id]}
    history = history.model_copy(update={"batches": (current, alternative, after, before)})
    (match,) = annotation_precedents(history, inputs, _PARAMS).matches
    assert match.inspection_counts.defective == 1
    assert match.reworked_batch_id == after.id


def test_independent_tasks_need_not_repeat_the_previous_samples_duplicate_links() -> None:
    """An old span correction remains relevant to new samples with different neighbors."""
    pair = NearDuplicatePair(sample_id="previous", other_sample_id="neighbor")
    neighbor = _record("neighbor", invalid=False)
    batches = _history_batches()
    for batch_id in ("original", "repair"):
        batch = batches[batch_id]
        batches[batch_id] = AnnotationBatch(
            annotations=(*batch.annotations, neighbor), near_duplicates=(pair,)
        )
    history = _history(batches)
    (match,) = annotation_precedents(history, batches, _PARAMS).matches
    assert match.timing == "prior_rework"
    assert match.code == "invalid_span"
    assert match.previous_sample_id == "previous"
    assert match.sample_id == "different"
    batches["repair"] = batches["repair"].model_copy(update={"near_duplicates": ()})
    assert annotation_precedents(history, batches, _PARAMS).matches == ()


def test_repeated_findings_on_one_prior_record_contribute_one_observation() -> None:
    """Even multiple corrected spans on one record represent one prior sample."""
    batches = _history_batches()
    old = _record("previous")
    extra = AnnotationSpan(category="name", start=-1, end=4)
    batches["original"] = _batch(old.model_copy(update={"spans": (*(old.spans or ()), extra)}))
    history = _history(batches)
    assert len(history.batches[-1].result.findings) == 2
    (match,) = annotation_precedents(history, batches, _PARAMS).matches
    assert match.inspection_counts.not_inspected == 1
    window = ReviewWindow(overview=history, inputs=batches, truncated=False)
    assert window.source_files() == ("different", "previous")
    batches["current"] = _batch(_record("wrong-sample"))
    assert annotation_precedents(history, batches, _PARAMS).matches == ()


@pytest.mark.parametrize("new_bound", [None, 12])
def test_changed_text_length_cannot_turn_an_unrelated_edit_into_a_repair(
    new_bound: int | None,
) -> None:
    """Removing or increasing the text length can hide the original invalid span."""
    invalid = AnnotationSpan(category="name", start=8, end=11)
    other = AnnotationSpan(category="name", start=1, end=2)
    old = AnnotationRecord(sample_id="a", annotator_id="r", text_length=10, spans=(invalid, other))
    edited = old.model_copy(
        update={"text_length": new_bound, "spans": (invalid, other.model_copy(update={"end": 3}))}
    )
    batches = {
        "original": _batch(old),
        "repair": _batch(edited),
        "current": _batch(old.model_copy(update={"sample_id": "b"})),
    }
    history = _history(batches)
    assert not history.batches[1].result.findings
    result = annotation_precedents(history, batches, _PARAMS)
    assert result.finding_count == 1
    assert result.status == "no_match"


@pytest.mark.parametrize("dimension", ["image_width", "image_height"])
@pytest.mark.parametrize("new_bound", [None, 120])
def test_changed_image_bounds_cannot_mask_an_invalid_box(
    dimension: str, new_bound: int | None
) -> None:
    """Changing the declared canvas cannot prove that the unchanged box was corrected."""
    invalid = AnnotationBox(category="boat", x1=75, y1=75, x2=110, y2=110)
    other = AnnotationBox(category="boat", x1=1, y1=1, x2=20, y2=20)
    old = AnnotationRecord(
        sample_id="a", annotator_id="r", boxes=(invalid, other), image_width=120, image_height=120
    ).model_copy(update={dimension: 100})
    edited = old.model_copy(
        update={dimension: new_bound, "boxes": (invalid, other.model_copy(update={"x1": 2}))}
    )
    batches = {
        "original": _batch(old),
        "repair": _batch(edited),
        "current": _batch(old.model_copy(update={"sample_id": "b"})),
    }
    history = _history(batches)
    assert not history.batches[1].result.findings
    result = annotation_precedents(history, batches, _PARAMS)
    assert result.finding_count == 1
    assert result.status == "no_match"


def test_polygon_edits_require_the_same_canvas_even_if_bounds_were_missing() -> None:
    """Compare directly recorded polygon edits only within the same coordinate frame."""
    old = AnnotationRecord(
        sample_id="a", annotator_id="r", polygons=(_rectangle(40), _rectangle(60))
    )
    fixed = old.model_copy(update={"polygons": (_rectangle(60),)})
    resized = fixed.model_copy(update={"image_width": 100})
    assert changed_field(old, fixed, "inside_larger_same_label", "polygons")
    assert not changed_field(old, resized, "inside_larger_same_label", "polygons")
