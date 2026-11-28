# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Offline label-ranking and grouped threshold checks with independently generated truth."""

from hashlib import sha256
from statistics import mean
from typing import Literal

import pytest
from pydantic import ValidationError

from datakeel.annotation_qa.prediction import rank_predictions
from datakeel.core.annotation_prediction_models import (
    PredictionArtifact,
    PredictionRow,
    PredictionSnapshot,
    PredictionTarget,
    RankingPolicy,
)

_BINARY = ("absent", "present")


def _digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def _row(index: int, label: str, p1: float, group: str = "batch-a") -> PredictionRow:
    sample = f"{group}-{index:02d}"
    return PredictionRow(
        sample_id=sample,
        content_revision=_digest(sample),
        group=group,
        observed_label=label,
        p1=p1,
        predictor_digest=_digest(group),
        fold_id=f"fold-{index % 2}",
        training_group=group,
        provenance="out_of_fold",
    )


def _artifact(
    rows: tuple[PredictionRow, ...],
    classes: tuple[str, ...] = _BINARY,
    scope: Literal["group_specific", "global"] = "group_specific",
) -> PredictionArtifact:
    return PredictionArtifact(
        schema_version="1", class_order=classes, predictor_scope=scope, rows=rows
    )


def _snapshot(rows: tuple[PredictionRow, ...]) -> PredictionSnapshot:
    return PredictionSnapshot(
        samples=tuple(
            PredictionTarget(
                sample_id=row.sample_id,
                content_revision=row.content_revision,
                group=row.group,
                observed_label=row.observed_label,
            )
            for row in rows
        )
    )


def _cohort(
    negative_scores: tuple[float, ...], positive_scores: tuple[float, ...]
) -> tuple[PredictionRow, ...]:
    return tuple(
        _row(index, label, score)
        for index, (label, score) in enumerate(
            [(_BINARY[0], value) for value in negative_scores]
            + [(_BINARY[1], value) for value in positive_scores]
        )
    )


def _noisy_batch(
    group: str,
    truth: tuple[int, ...],
    flipped: set[int],
    scores: tuple[float, ...],
) -> tuple[tuple[PredictionRow, ...], set[str]]:
    rows = tuple(
        _row(index, _BINARY[true_label ^ (index in flipped)], scores[index], group)
        for index, true_label in enumerate(truth)
    )
    return rows, {rows[index].sample_id for index in flipped}


def test_unequal_noise_and_class_imbalance_measure_group_yield_and_precision_at_five() -> None:
    """Recover planted flips and count a confident model mistake as wasted review budget."""
    batch_a, errors_a = _noisy_batch(
        "batch-a", (0,) * 12 + (1,) * 8, {10, 11, 12, 13}, (0.125,) * 12 + (0.875,) * 8
    )
    batch_b, errors_b = _noisy_batch(
        "batch-b", (0,) * 27 + (1,) * 3, {2}, (0.375,) * 27 + (0.0625, 0.625, 0.625)
    )
    rows = batch_a + batch_b
    report = rank_predictions(_artifact(rows), _snapshot(rows))
    group_a, group_b = report.groups
    assert (group_a.mode, group_b.mode) == ("group_oof", "group_oof")
    assert (group_a.negative_count, group_a.positive_count) == (12, 8)
    assert (group_b.negative_count, group_b.positive_count) == (26, 4)
    assert (group_a.negative_threshold, group_a.positive_threshold) == (0.25, 0.6875)
    assert (group_b.negative_threshold, group_b.positive_threshold) == (0.375, 0.421875)
    for group, gold, expected_precision in (("batch-a", errors_a, 1), ("batch-b", errors_b, 0.5)):
        candidates = {
            item.row.sample_id
            for item in report.ranked
            if item.row.group == group and item.threshold_conflict
        }
        hits = len(candidates & gold)
        assert hits / len(candidates) == expected_precision
        assert hits / len(gold) == 1
    gold = errors_a | errors_b
    reviewed = {item.row.sample_id for item in report.ranked[:5]}
    assert len(reviewed & gold) / 5 == 0.8
    assert len(gold) / len(rows) == 0.1
    # A pooled negative threshold of ~0.336 would miss batch-b's flipped positive at 0.375.
    assert group_b.negative_threshold == batch_b[2].p1
    replay = rank_predictions(_artifact(rows[::-1]), _snapshot(rows[::-1]))
    assert replay.model_dump_json() == report.model_dump_json()


def test_biased_predictor_puts_correct_minority_examples_first() -> None:
    """Every minority prediction is confidently wrong despite clean, held-out labels."""
    truth = (0,) * 27 + (1,) * 3
    rows, actual_errors = _noisy_batch("batch-b", truth, set(), (0.0625,) * 27 + (0.03125,) * 3)
    report = rank_predictions(_artifact(rows), _snapshot(rows))
    expected_minority = {
        row.sample_id for row, true_label in zip(rows, truth, strict=True) if true_label
    }
    reviewed = {item.row.sample_id for item in report.ranked[:3]}
    assert reviewed == expected_minority
    assert len(reviewed & actual_errors) / 3 == 0
    assert report.groups[0].mode == "insufficient_evidence"
    assert "overlapping_thresholds" in report.groups[0].reasons
    assert all(item.threshold_conflict is None for item in report.ranked)


def test_multiclass_scores_disagree_on_order_and_ties_replay_by_identity() -> None:
    """The strongest alternative can reverse a self-confidence ranking."""
    distributions = ((0.25, 0.375, 0.375), (0.3125, 0.6875, 0), (0.25, 0.375, 0.375))
    rows = tuple(
        PredictionRow.model_validate(
            {**_row(index, "red", 0).model_dump(), "p1": None, "probabilities": probabilities}
        )
        for index, probabilities in enumerate(distributions)
    )
    classes = ("red", "blue", "yellow")
    artifact, snapshot = _artifact(rows, classes), _snapshot(rows)
    for metric, expected_order in (
        ("self_confidence", (0, 2, 1)),
        ("normalized_margin", (1, 0, 2)),
    ):
        policy = RankingPolicy.model_validate({"metric": metric})
        report = rank_predictions(artifact, snapshot, policy)
        assert report.class_order == classes
        assert [item.row.sample_id for item in report.ranked] == [
            rows[i].sample_id for i in expected_order
        ]
        assert {item.row.sample_id: item.normalized_margin for item in report.ranked} == {
            rows[0].sample_id: 0.4375,
            rows[1].sample_id: 0.3125,
            rows[2].sample_id: 0.4375,
        }
        for item in report.ranked:
            assert item.self_confidence == distributions[rows.index(item.row)][0]
            quality = (
                item.self_confidence if metric == "self_confidence" else item.normalized_margin
            )
            assert item.suspicion == 1 - quality
            assert item.threshold_conflict is None
        assert "multiclass" in report.groups[0].reasons
        replay = rank_predictions(_artifact(rows[::-1], classes), _snapshot(rows[::-1]), policy)
        assert replay.model_dump_json() == report.model_dump_json()


def test_binary_encoding_binds_p1_to_second_label_and_supports_endpoint_probabilities() -> None:
    """Explicit class order gives binary vectors and p1 the same numerical meaning."""
    rows = _cohort((0, 0, 1), (1, 1, 0))
    reversed_labels = _BINARY[::-1]
    # Encode p1 against class_order[1], which is now the string "absent".
    vectors = tuple(
        PredictionRow.model_validate(
            {**row.model_dump(), "p1": None, "probabilities": (1 - row.p1, row.p1)}
        )
        for row in rows
        if row.p1 is not None
    )
    scalar = rank_predictions(_artifact(rows, reversed_labels), _snapshot(rows))
    explicit = rank_predictions(_artifact(vectors, reversed_labels), _snapshot(vectors))
    assert scalar.groups == explicit.groups
    assert [item.model_dump(exclude={"row"}) for item in scalar.ranked] == [
        item.model_dump(exclude={"row"}) for item in explicit.ranked
    ]
    assert [item.row.sample_id for item in scalar.ranked[:4]] == [
        rows[i].sample_id for i in (0, 1, 3, 4)
    ]


def test_stale_missing_or_changed_targets_cannot_influence_fit_or_enter_queue() -> None:
    """Report each binding failure while preserving the fit from exact current targets."""
    valid = _cohort((0.125,) * 3, (0.875,) * 3)
    invalid = tuple(_row(index, _BINARY[0], 1) for index in range(6, 10))
    snapshot = _snapshot(valid + invalid).samples
    unseen = _snapshot((_row(10, _BINARY[0], 0.5),)).samples[0]
    current = PredictionSnapshot(
        samples=(
            *snapshot[:6],
            snapshot[6].model_copy(update={"content_revision": _digest("changed")}),
            snapshot[7].model_copy(update={"group": "batch-b"}),
            snapshot[8].model_copy(update={"observed_label": _BINARY[1]}),
            unseen,
        )
    )
    report = rank_predictions(_artifact(valid + invalid), current)
    baseline = rank_predictions(_artifact(valid), _snapshot(valid))
    assert report.ranked == baseline.ranked
    assert report.groups[0].model_dump(exclude={"reasons"}) == baseline.groups[0].model_dump(
        exclude={"reasons"}
    )
    assert tuple(item.current_target for item in report.excluded) == (*current.samples[6:9], None)
    assert report.missing_prediction_ids == (unseen.sample_id,)
    assert [(item.row.sample_id, item.reason) for item in report.excluded] == [
        (invalid[0].sample_id, "stale_revision"),
        (invalid[1].sample_id, "target_mismatch"),
        (invalid[2].sample_id, "target_mismatch"),
        (invalid[3].sample_id, "missing_target"),
    ]


@pytest.mark.parametrize(
    ("metadata", "reason"),
    [
        ({"provenance": "in_sample"}, "in_sample"),
        ({"provenance": "unknown"}, "unknown_provenance"),
        ({"fold_id": None}, "missing_fold"),
        (
            {"training_group": "batch-b", "predictor_digest": _digest("other-run")},
            "training_group_mismatch",
        ),
        ({"training_group": None}, "training_group_mismatch"),
    ],
)
def test_unverified_predictions_stay_descriptive_and_do_not_train_thresholds(
    metadata: dict[str, object], reason: str
) -> None:
    """An ineligible extreme score cannot contaminate or inherit an OOF group threshold."""
    eligible = _cohort((0.125,) * 3, (0.875,) * 3)
    extra = PredictionRow.model_validate({**_row(6, _BINARY[0], 1).model_dump(), **metadata})
    mixed = (*eligible, extra)
    report = rank_predictions(_artifact(mixed), _snapshot(mixed))
    assert (report.groups[0].negative_threshold, report.groups[0].negative_count) == (0.125, 3)
    assert report.groups[0].mode == "group_oof"
    item = next(item for item in report.ranked if item.row == extra)
    assert item.provenance_issue == reason
    assert item.threshold_conflict is None
    assert item.suspicion == 1
    unsupported = rank_predictions(_artifact((extra,)), _snapshot((extra,)))
    assert unsupported.groups[0].mode == "insufficient_evidence"
    assert unsupported.ranked[0].threshold_conflict is None


@pytest.mark.parametrize(
    ("negative_scores", "positive_scores", "reason"),
    [
        ((0.125, 0.125, 0.25), (), "missing_class"),
        ((0.125,) * 30, (0.875, 0.75), "small_class"),
        ((0.5,) * 3, (0.5,) * 3, "overlapping_thresholds"),
        ((0.1,) * 4, (0.1,) * 3, "overlapping_thresholds"),
        ((0.75,) * 3, (0.25,) * 3, "overlapping_thresholds"),
    ],
)
def test_class_support_or_overlapping_means_abstain_for_whole_group(
    negative_scores: tuple[float, ...], positive_scores: tuple[float, ...], reason: str
) -> None:
    """Large totals cannot compensate for tiny class counts or unseparated confident regions."""
    rows = _cohort(negative_scores, positive_scores)
    report = rank_predictions(_artifact(rows), _snapshot(rows))
    assert report.groups[0].mode == "insufficient_evidence"
    assert reason in report.groups[0].reasons
    if reason == "overlapping_thresholds":
        assert report.groups[0].negative_threshold == mean(negative_scores)
        assert report.groups[0].positive_threshold == mean(positive_scores)
    else:
        assert report.groups[0].negative_threshold is None
        assert report.groups[0].positive_threshold is None
    assert all(item.threshold_conflict is None for item in report.ranked)


def test_opposite_threshold_equality_counts_in_both_directions() -> None:
    """Attaining the opposite-class mean exactly suffices for either observed label."""
    rows = _cohort((0, 0, 0.75), (1, 1, 0.25))
    report = rank_predictions(_artifact(rows), _snapshot(rows))
    assert (report.groups[0].negative_threshold, report.groups[0].positive_threshold) == (
        0.25,
        0.75,
    )
    assert {item.row.sample_id for item in report.ranked if item.threshold_conflict} == {
        rows[2].sample_id,
        rows[5].sample_id,
    }


def test_changing_minimum_class_support_only_affects_threshold_decisions() -> None:
    """A caller can request stronger support and retain the raw ordering at the same time."""
    rows = _cohort((0.125,) * 8, (0.875,) * 3)
    artifact, snapshot = _artifact(rows), _snapshot(rows)
    before = rank_predictions(artifact, snapshot)
    after = rank_predictions(artifact, snapshot, RankingPolicy(min_per_class=4))
    assert before.groups[0].mode == "group_oof"
    assert after.groups[0].mode == "insufficient_evidence"
    assert "small_class" in after.groups[0].reasons
    assert [item.row.sample_id for item in after.ranked] == [
        item.row.sample_id for item in before.ranked
    ]
    assert all(item.threshold_conflict is None for item in after.ranked)


def test_global_predictor_produces_explained_heuristic_only() -> None:
    """Honest OOF predictions from a shared training population still have global lineage."""
    rows = tuple(
        row.model_copy(update={"training_group": None, "predictor_digest": _digest("global")})
        for row in _cohort((0.125, 0.125, 0.875), (0.875, 0.875, 0.125))
    )
    report = rank_predictions(_artifact(rows, scope="global"), _snapshot(rows))
    assert report.groups[0].mode == "global_heuristic"
    assert "global_predictor" in report.groups[0].reasons
    assert {item.row.sample_id for item in report.ranked if item.threshold_conflict} == {
        rows[2].sample_id,
        rows[5].sample_id,
    }


def test_single_fold_or_mixed_predictor_lineage_cannot_support_group_estimate() -> None:
    """Both documented folds and coherent predictor provenance are required."""
    valid = _cohort((0.125,) * 3, (0.875,) * 3)
    one_fold = tuple(row.model_copy(update={"fold_id": "fold-0"}) for row in valid)
    mixed = (*valid[:-1], valid[-1].model_copy(update={"predictor_digest": _digest("alternative")}))
    for rows, reason in ((one_fold, "insufficient_folds"), (mixed, "mixed_predictors")):
        report = rank_predictions(_artifact(rows), _snapshot(rows))
        assert report.groups[0].mode == "insufficient_evidence"
        assert reason in report.groups[0].reasons
        assert all(item.threshold_conflict is None for item in report.ranked)


@pytest.mark.parametrize(
    ("scope", "reason"),
    [("group_specific", "shared_group_predictor"), ("global", "mixed_predictors")],
)
def test_lineage_conflicts_across_groups_abstain_for_both_groups(
    scope: Literal["group_specific", "global"], reason: str
) -> None:
    """Detect a reused group-specific model or a purported global run with two identities."""
    truth = (0,) * 3 + (1,) * 3
    scores = (0.125,) * 3 + (0.875,) * 3
    batch_a, _ = _noisy_batch("batch-a", truth, set(), scores)
    batch_b, _ = _noisy_batch("batch-b", truth, set(), scores)
    rows = tuple(
        row.model_copy(
            update={"predictor_digest": _digest("shared")}
            if scope == "group_specific"
            else {"training_group": None}
        )
        for row in batch_a + batch_b
    )
    report = rank_predictions(_artifact(rows, scope=scope), _snapshot(rows))
    assert len(report.groups) == 2
    assert all(
        group.mode == "insufficient_evidence" and reason in group.reasons for group in report.groups
    )
    assert all(item.threshold_conflict is None for item in report.ranked)


@pytest.mark.parametrize(
    "changes",
    [
        {"p1": None},
        {"p1": True},
        {"p1": "0.5"},
        {"p1": -0.01},
        {"p1": 1.01},
        {"p1": float("nan")},
        {"p1": float("inf")},
        {"probabilities": (0.5, 0.5)},
        {"p1": None, "probabilities": (0.45, 0.45)},
        {"p1": None, "probabilities": (-0.125, 1.125)},
        {"p1": None, "probabilities": (float("nan"), 1)},
        {"observed_label": "undeclared"},
        {"fold_id": " "},
        {"group": " "},
        {"predictor_digest": "invalid"},
        {"content_revision": "invalid"},
        {"extra_input": True},
    ],
)
def test_bad_prediction_inputs_are_rejected(changes: dict[str, object]) -> None:
    """Reject malformed scores, identities and provenance before producing a ranking."""
    artifact = _artifact((_row(0, _BINARY[0], 0.5),))
    raw_row = {**artifact.rows[0].model_dump(), **changes}
    with pytest.raises(ValidationError):
        PredictionArtifact.model_validate({**artifact.model_dump(), "rows": [raw_row]})


def test_artifact_and_snapshot_validate_unique_identities_versions_and_vocabularies() -> None:
    """Ambiguous rows, class order and binary encodings fail at the JSON boundary."""
    row = _row(0, _BINARY[0], 0.125)
    artifact = _artifact((row,))
    for overrides in (
        {"schema_version": "2"},
        {"class_order": ["absent"]},
        {"class_order": ["absent", "absent"]},
        {"class_order": ["absent", "present", "other"]},
        {"rows": [row, row]},
        {"rows": [{**row.model_dump(), "p1": None, "probabilities": [0.125, 0.375, 0.5]}]},
        {"extra_input": True},
    ):
        with pytest.raises(ValidationError):
            PredictionArtifact.model_validate({**artifact.model_dump(), **overrides})
    with pytest.raises(ValidationError):
        _snapshot((row, row))
    with pytest.raises(ValidationError):
        RankingPolicy(min_per_class=1)


def test_versioned_inputs_round_trip_and_report_preserves_reviewed_evidence() -> None:
    """All scored and excluded evidence retains its source fields through serialization."""
    rows = _cohort((0.125,) * 3, (0.875,) * 3)
    artifact = _artifact(rows)
    snapshot = _snapshot(rows[:-1])
    encoded = artifact.model_dump_json()
    assert PredictionArtifact.model_validate_json(encoded) == artifact
    report = rank_predictions(artifact, snapshot)
    assert {item.row for item in (*report.ranked, *report.excluded)} == set(rows)
    assert type(report).model_validate_json(report.model_dump_json()) == report
    assert artifact.model_dump_json() == encoded
    with pytest.raises(ValidationError, match="frozen"):
        rows[0].p1 = 0.25
    with pytest.raises(ValidationError, match="frozen"):
        report.ranked = ()


@pytest.mark.parametrize("metric", ["self_confidence", "normalized_margin"])
def test_tiny_binary_probabilities_preserve_both_ends_of_review_order(
    metric: Literal["self_confidence", "normalized_margin"],
) -> None:
    """Distinct tail probabilities retain priority when their complements round to one."""
    rows = (
        _row(0, "present", 1e-17),
        _row(1, "present", 1e-19),
        _row(2, "absent", 1e-19),
        _row(3, "absent", 1e-17),
    )
    ranked = rank_predictions(_artifact(rows), _snapshot(rows), RankingPolicy(metric=metric)).ranked
    assert [item.row for item in ranked] == [rows[1], rows[0], rows[3], rows[2]]
    assert [item.self_confidence for item in ranked] == [1e-19, 1e-17, 1, 1]
    assert [item.normalized_margin for item in ranked] == [1e-19, 1e-17, 1, 1]
    assert [item.suspicion for item in ranked] == [1, 1, 1e-17, 1e-19]


def test_in_sample_claim_for_different_training_group_invalidates_shared_digest() -> None:
    """An in-sample score cannot establish a second training scope for the same manifest."""
    eligible = _cohort((0.125,) * 3, (0.875,) * 3)
    contradictory = _row(0, "present", 1, group="batch-b").model_copy(
        update={"predictor_digest": eligible[0].predictor_digest, "provenance": "in_sample"}
    )
    rows = (*eligible, contradictory)
    report = rank_predictions(_artifact(rows), _snapshot(rows))
    evidence = next(group for group in report.groups if group.group == "batch-a")
    assert evidence.mode == "insufficient_evidence"
    assert "shared_group_predictor" in evidence.reasons
    assert (evidence.negative_count, evidence.positive_count) == (3, 3)
    assert all(item.threshold_conflict is None for item in report.ranked)


def test_snapshot_group_without_any_predictions_receives_explicit_abstention() -> None:
    """A wholly uncovered business group remains visible to reviewers checking coverage."""
    present = _cohort((0.125,) * 3, (0.875,) * 3)
    missing = (_row(0, "absent", 0.125, "batch-b"), _row(1, "present", 0.875, "batch-b"))
    report = rank_predictions(_artifact(present), _snapshot(present + missing))
    covered, uncovered = report.groups
    assert (covered.group, covered.mode) == ("batch-a", "group_oof")
    assert (uncovered.group, uncovered.mode) == ("batch-b", "insufficient_evidence")
    assert "missing_prediction" in uncovered.reasons
    assert (uncovered.negative_count, uncovered.positive_count) == (0, 0)
    assert report.missing_prediction_ids == tuple(row.sample_id for row in missing)
