# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Generated crops exercise retrieval, leakage exclusion and blind retrospective comparison."""

import math

import pytest

from datakeel.annotation_qa.hard_examples import evaluate_hard_examples, select_hard_examples
from datakeel.core.hard_example_models import (
    HardExampleReport,
    HardExampleRequest,
    HardExampleReview,
    HardExampleReviews,
    HardExampleRow,
)
from datakeel.core.vector_models import vector_hash

_ENCODER = "e" * 64


def _row(
    name: str,
    vector: tuple[float, ...] = (1.0, 0.0),
    risk: float = 0.0,
    **changes: object,
) -> HardExampleRow:
    return HardExampleRow.model_validate(
        {
            "region_id": name,
            "sample_id": f"sample-{name}",
            "content_revision": vector_hash(name),
            "source_group": f"capture-{name}",
            "duplicate_group": f"near-{name}",
            "split": "train",
            "encoder_digest": _ENCODER,
            "vector": vector,
            "risk_score": risk,
            **changes,
        }
    )


def _request(
    *rows: HardExampleRow, seeds: tuple[str, ...] = ("seed",), **changes: object
) -> HardExampleRequest:
    return HardExampleRequest.model_validate(
        {
            "schema_version": "1",
            "confirmed_seed_ids": seeds,
            "rows": rows,
            "dataset_id": "crops",
            "version_id": "v1",
            "encoder_digest": _ENCODER,
            "budget": 2,
            **changes,
        }
    )


def _pool() -> tuple[HardExampleRow, ...]:
    return (
        _row("seed-a"),
        _row("seed-b", (0.0, 1.0)),
        _row("a", risk=0.2),
        _row("b", risk=0.3),
        _row("c", (1.0, 3.0), risk=0.4),
        _row("d", (-1.0, -1.0), risk=0.5),
    )


def _select(**changes: object) -> HardExampleReport:
    return select_hard_examples(_request(*_pool(), seeds=("seed-a", "seed-b"), **changes))


def _ids(report: HardExampleReport) -> dict[str, list[str]]:
    return {run.strategy: [pick.region_id for pick in run.picks] for run in report.strategies}


def test_four_strategies_pick_fixed_budget_with_measured_reasons() -> None:
    """Raw similarity repeats the same viewpoint, while the second seed adds coverage."""
    report = _select()
    assert _ids(report) == {
        "random": ["c", "b"],
        "risk": ["d", "c"],
        "similarity": ["a", "b"],
        "diverse": ["a", "c"],
    }
    assert (report.eligible_regions, report.eligible_groups, report.shortfall) == (4, 4, 0)
    random, risk, similar, diverse = report.strategies
    assert random.picks[0].score == pytest.approx(0.9174949650780637)
    assert risk.picks[0].score == risk.picks[0].risk_score == 0.5
    assert risk.picks[0].similarity == pytest.approx(-1 / math.sqrt(2))
    assert risk.picks[0].nearest_seed_id == "seed-a"
    assert similar.picks[0].score == similar.picks[0].similarity == 1.0
    assert diverse.picks[0].redundancy is None
    choice = diverse.picks[1]
    assert (choice.rank, choice.nearest_seed_id) == (2, "seed-b")
    assert choice.similarity == pytest.approx(3 / math.sqrt(10))
    assert choice.redundancy == pytest.approx(1 / math.sqrt(10))
    assert choice.score == pytest.approx((0.6 * 3 - 0.4) / math.sqrt(10))
    assert "vector" not in report.model_dump_json()
    assert HardExampleReport.model_validate_json(report.model_dump_json()) == report


def test_proportional_float32_vectors_share_exact_scores() -> None:
    """Independent norm rounding must not give a scaled copy priority over an exact match."""
    request = _request(
        _row("seed", (0, 1, 1)),
        _row("a", (0, 1, 1)),
        _row("b", (0, 3, 3)),
        _row("c", (1e-5, 1, 1)),
        _row("d", (0, -1, -1)),
        budget=4,
    )
    similar, diverse = select_hard_examples(request).strategies[2:]
    assert [pick.region_id for pick in similar.picks] == ["a", "b", "c", "d"]
    assert diverse.picks[0].region_id == "a"
    assert similar.picks[0].similarity == similar.picks[1].similarity == 1.0
    assert 0.99 < similar.picks[2].similarity < 1.0
    assert similar.picks[3].similarity == -1.0


def test_shuffling_inputs_is_replayable_and_budget_policy_is_frozen() -> None:
    """Keep exact ties stable, cover all inputs with the checksum and separate exploration."""
    original = _select()
    swapped = _request(*reversed(_pool()), seeds=("seed-b", "seed-a"))
    assert HardExampleRequest.model_validate_json(swapped.model_dump_json(), strict=True) == swapped
    assert select_hard_examples(swapped) == original
    assert _ids(_select(diversity_weight=0.0))["diverse"] == ["a", "b"]
    assert _ids(_select(diversity_weight=1.0))["diverse"] == ["a", "d"]
    changed_seed = _select(random_seed=27)
    assert _ids(changed_seed)["random"] != _ids(original)["random"]
    assert changed_seed.strategies[1:] == original.strategies[1:]
    changed_version = _select(version_id="v2")
    assert changed_version.strategies == original.strategies
    assert changed_version.request_digest != original.request_digest
    assert changed_version.selection_digest != original.selection_digest


def test_diversity_uses_all_previously_selected_regions() -> None:
    """The third choice must avoid the first crop even when unrelated to the second."""
    report = select_hard_examples(
        _request(
            _row("seed"),
            _row("a"),
            _row("b", (0, 1)),
            _row("c", (1, 0)),
            _row("d", (1, 1)),
            diversity_weight=1.0,
            budget=3,
        )
    )
    diverse = report.strategies[-1].picks
    assert [item.region_id for item in diverse] == ["a", "b", "d"]
    assert diverse[-1].redundancy == pytest.approx(1 / math.sqrt(2))


def test_leakage_is_transitive_across_distinct_identity_namespaces() -> None:
    """A mixed chain of acquisition, near duplicate and exact-content links stays blocked."""
    report = select_hard_examples(
        _request(
            _row("seed"),
            _row("other-crop", sample_id="sample-seed", content_revision=vector_hash("seed")),
            _row("same-take", source_group="capture-other-crop"),
            _row("near-train", duplicate_group="near-same-take"),
            _row("holdout", split="test"),
            _row("val", split="val"),
            _row("held-copy", content_revision=vector_hash("holdout")),
            _row("related", duplicate_group="near-held-copy"),
            _row("further", source_group="capture-related"),
            _row("valid", source_group="near-val"),
            budget=4,
        )
    )
    assert {item.region_id: item.reason for item in report.exclusions} == {
        "seed": "seed",
        "other-crop": "seed_group",
        "same-take": "seed_group",
        "near-train": "seed_group",
        "holdout": "held_out",
        "val": "held_out",
        "held-copy": "held_out_group",
        "related": "held_out_group",
        "further": "held_out_group",
    }
    assert report.eligible_regions == 1
    assert report.shortfall == 3
    assert all(ids == ["valid"] for ids in _ids(report).values())


@pytest.mark.parametrize("split", ["test", "val"])
def test_contaminated_or_held_out_seeds_reject_the_experiment(split: str) -> None:
    """An already-leaked seed cannot be repaired by excluding just its linked candidates."""
    with pytest.raises(ValueError, match="seed_leakage"):
        select_hard_examples(_request(_row("seed", split=split)))
    with pytest.raises(ValueError, match="seed_leakage"):
        select_hard_examples(
            _request(
                _row("seed"),
                _row("bridge", source_group="capture-seed"),
                _row("held", split=split, duplicate_group="near-bridge"),
            )
        )


def test_shared_component_gives_each_strategy_one_slot() -> None:
    """Pick a representative after scoring, never give multi-crop photos extra budget."""
    original = _request(
        _row("seed"),
        _row("a"),
        _row("b", (-1, 0), risk=1.0, duplicate_group="near-a"),
        _row("c", (1, 1), source_group="capture-b"),
        _row("d", (2, 1), risk=0.1),
        budget=3,
    )
    report = select_hard_examples(original)
    assert (report.eligible_regions, report.eligible_groups, report.shortfall) == (4, 2, 1)
    assert _ids(report)["risk"] == ["b", "d"]
    assert _ids(report)["similarity"] == ["a", "d"]
    assert all(len(ids) == 2 and "d" in ids for ids in _ids(report).values())
    fewer = select_hard_examples(_request(_row("seed"), _row("a"), _row("d")))
    random_draws = [pick.score for pick in report.strategies[0].picks]
    assert random_draws == [pick.score for pick in fewer.strategies[0].picks]


def test_held_out_vectors_cannot_change_queues() -> None:
    """Record input drift while keeping validation data out of selection scores."""
    pool = [_row("seed"), _row("a"), _row("b", (0, 1))]
    first = select_hard_examples(_request(*pool, _row("held", split="val")))
    second = select_hard_examples(_request(*pool, _row("held", (-1, 0), 1.0, split="val")))
    assert first.strategies == second.strategies
    assert first.request_digest != second.request_digest


def _review(name: str, error_id: str | None, *, cost: int = 100) -> HardExampleReview:
    return HardExampleReview(
        region_id=name,
        content_revision=vector_hash(name),
        error_id=error_id,
        review_ms=60_000,
        cost_nanos=cost,
    )


def _reviews(report: HardExampleReport, *rows: HardExampleReview) -> HardExampleReviews:
    return HardExampleReviews(
        schema_version="1", selection_digest=report.selection_digest, rows=rows
    )


def test_review_totals_are_comparable_and_distinguish_independent_errors() -> None:
    """Reused blind decisions are charged once per selected region in each strategy."""
    report = _select()
    rows = (_review("a", "repeat"), _review("b", "repeat"), _review("c", None), _review("d", None))
    measured = evaluate_hard_examples(report, _reviews(report, *rows))
    assert measured == evaluate_hard_examples(report, _reviews(report, *reversed(rows)))
    assert measured.selection_digest == report.selection_digest
    assert measured.currency == "CNY"
    random, risk, similar, diverse = measured.strategies
    assert random.reviewed == risk.reviewed == similar.reviewed == diverse.reviewed == 2
    assert (similar.confirmed_errors, similar.independent_errors) == (2, 1)
    assert (similar.review_ms, similar.cost_nanos) == (120_000, 200)
    assert (similar.errors_per_hour, similar.cost_per_error_nanos) == (30.0, 200.0)
    assert (risk.independent_errors, risk.errors_per_hour, risk.cost_per_error_nanos) == (
        0,
        0,
        None,
    )
    changed = _reviews(report, *rows[:2], _review("c", "other", cost=50), _review("d", None))
    revised = evaluate_hard_examples(report, changed)
    assert measured.reviews_digest != revised.reviews_digest
    assert revised.strategies[2] == similar
    assert revised.strategies[3].independent_errors == 2
    assert revised.strategies[3].cost_per_error_nanos == 75


def test_empty_training_pool_is_explicit_and_unmeasured() -> None:
    """No candidates means no denominator and no backfill from evaluation data."""
    report = select_hard_examples(_request(_row("seed"), _row("test", split="test")))
    assert report.shortfall == 2
    assert report.eligible_groups == 0
    metrics = evaluate_hard_examples(report, _reviews(report)).strategies
    assert all(item.reviewed == 0 and item.errors_per_hour is None for item in metrics)


def test_verdicts_bind_the_exact_frozen_union_and_revisions() -> None:
    """Reject missing, extra, stale, duplicated and cross-version review data."""
    report = select_hard_examples(_request(_row("seed"), _row("a")))
    valid = _review("a", None)
    stale = valid.model_copy(update={"content_revision": "0" * 64})
    for rows in [(), (valid, _review("seed", "unexpected")), (stale,)]:
        with pytest.raises(ValueError, match="review_mismatch"):
            evaluate_hard_examples(report, _reviews(report, *rows))
    with pytest.raises(ValueError, match="duplicate_review"):
        _reviews(report, valid, valid)
    with pytest.raises(ValueError, match="wrong_selection"):
        evaluate_hard_examples(report, _reviews(_select(), valid))
    with pytest.raises(ValueError, match="selection_modified"):
        evaluate_hard_examples(
            report.model_copy(update={"version_id": "different"}), _reviews(report, valid)
        )


def test_explicit_review_verdict_and_integer_costs_required() -> None:
    """A skipped field cannot silently become a human-confirmed negative."""
    data = _review("a", None).model_dump()
    for field in ("error_id", "cost_nanos", "review_ms"):
        with pytest.raises(ValueError, match="required"):
            HardExampleReview.model_validate(
                {key: val for key, val in data.items() if key != field}
            )
    for changes in [{"error_id": ""}, {"cost_nanos": -1}, {"review_ms": False}, {"review_ms": 0}]:
        with pytest.raises(ValueError, match="validation error"):
            HardExampleReview.model_validate({**data, **changes})


@pytest.mark.parametrize(
    "invalid",
    [
        {"vector": []},
        {"vector": [0, 0]},
        {"vector": [1e-99, 0]},
        {"vector": [1e50, 0]},
        {"vector": [1.0, float("nan")]},
        {"vector": [True, 2]},
        {"vector": [1, "2"]},
        {"vector": {1, 2}},
        {"risk_score": 1.1},
        {"risk_score": True},
        {"risk_score": float("inf")},
        {"source_group": " "},
        {"duplicate_group": "a\x00b"},
        {"region_id": "e\u0301"},
        {"split": "unspecified"},
        {"content_revision": "bad"},
        {"error_id": "truth"},
    ],
)
def test_invalid_or_leaking_row_is_rejected(invalid: dict[str, object]) -> None:
    """Validate canonical coordinates, keys, risks and absence of retrospective truth."""
    with pytest.raises(ValueError, match="validation error"):
        HardExampleRow.model_validate({**_row("x").model_dump(), **invalid})


def test_offline_request_cannot_alias_one_task_across_splits() -> None:
    """Reject a mixed-source upload before any trainer can rank a held-out task."""
    origin = {"task_id": "task", "box": (0, 0, 20, 20)}
    with pytest.raises(ValueError, match="ambiguous_task"):
        _request(
            _row("seed", origin=origin),
            _row("other", origin=origin),
            _row("held", origin=origin, split="test"),
        )


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"task_id": "other-task"}, "ambiguous_revision"),
        ({"pool_digest": "f" * 64}, "ambiguous_revision"),
        ({"box": (1, 0, 20, 20)}, "ambiguous_candidate"),
    ],
)
def test_offline_request_rejects_conflicting_revision_evidence(
    change: dict[str, object], message: str
) -> None:
    """One revision belongs to one task and pool, with fixed proposal coordinates."""
    origin = {
        "task_id": "task",
        "box": (0, 0, 20, 20),
        "revision_id": "rev",
        "pool_digest": "a" * 64,
        "candidate_id": "cand-00001",
    }
    with pytest.raises(ValueError, match=message):
        _request(
            _row("seed", origin=origin),
            _row(
                "second",
                sample_id="sample-seed",
                content_revision=vector_hash("seed"),
                origin=origin | change,
            ),
        )


def test_candidate_numbers_and_pool_digests_do_not_link_unrelated_tasks() -> None:
    """Two different images can independently produce the same proposal pool."""
    shared = {"box": (0, 0, 20, 20), "pool_digest": "a" * 64, "candidate_id": "cand-00001"}
    request = _request(
        _row("seed", origin={**shared, "task_id": "task1", "revision_id": "rev1"}),
        _row("other", origin={**shared, "task_id": "task2", "revision_id": "rev2"}),
    )
    restored = HardExampleRequest.model_validate_json(request.model_dump_json())
    assert select_hard_examples(restored).eligible_groups == 1


def test_shared_space_unique_identity_and_budget_are_validated() -> None:
    """Mixing models, ambiguous revisions, unknown seeds and excessive work fail closed."""
    seed = _row("seed")
    for row in [_row("other", (2,)), _row("other", encoder_digest="0" * 64)]:
        with pytest.raises(ValueError, match="incompatible_embedding"):
            _request(seed, row)
    with pytest.raises(ValueError, match="duplicate_region"):
        _request(seed, seed)
    with pytest.raises(ValueError, match="ambiguous_sample"):
        _request(seed, _row("other", sample_id="sample-seed"))
    for seeds in [("missing",), ("seed", "seed")]:
        with pytest.raises(ValueError, match="invalid_seeds"):
            _request(seed, seeds=seeds)
    for changes in [
        {"budget": 0},
        {"budget": 201},
        {"random_seed": True},
        {"diversity_weight": -1},
    ]:
        with pytest.raises(ValueError, match="validation error"):
            HardExampleRequest.model_validate({**_request(seed).model_dump(), **changes})


def test_capacity_bound_precedes_exact_scoring_and_never_truncates() -> None:
    """High region count and high dimensionality have separate comparison safeguards."""
    for width, count, reason in (
        (2048, 2049, "coordinate_limit"),
        (2048, 512, "comparison_limit"),
        (1, 2000, "comparison_limit"),
    ):
        base = _row("seed", (1.0,) * width)
        rows = [
            base.model_copy(
                update={
                    "region_id": str(i),
                    "sample_id": str(i),
                    "source_group": str(i),
                    "duplicate_group": str(i),
                    "content_revision": vector_hash(i),
                }
            )
            for i in range(count - 1)
        ]
        with pytest.raises(ValueError, match=reason):
            select_hard_examples(_request(base, *rows, budget=200))


def test_selection_report_checks_structure_before_verdicts() -> None:
    """Reject unbalanced comparisons and exposing training seeds in the review queues."""
    report = _select()
    data = report.model_dump()
    with pytest.raises(ValueError, match="incomplete_strategies"):
        HardExampleReport.model_validate({**data, "strategies": report.strategies[:-1]})
    with pytest.raises(ValueError, match="invalid_counts"):
        HardExampleReport.model_validate({**data, "shortfall": 1})
    first = report.strategies[0]
    seeded = first.picks[0].model_copy(update={"region_id": "seed-a"})
    bad = first.model_copy(update={"picks": (seeded, first.picks[1])})
    with pytest.raises(ValueError, match="invalid_picks"):
        HardExampleReport.model_validate({**data, "strategies": (bad, *report.strategies[1:])})


def test_modified_copies_are_revalidated_at_the_algorithm_boundary() -> None:
    """Python callers cannot use unchecked model copies to bypass budgets or alter a verdict."""
    request = _request(_row("seed"), _row("a"))
    with pytest.raises(ValueError, match="budget"):
        select_hard_examples(request.model_copy(update={"budget": 1000}))
    altered = request.rows[1].model_copy(update={"risk_score": -1})
    with pytest.raises(ValueError, match="risk_score"):
        select_hard_examples(request.model_copy(update={"rows": (request.rows[0], altered)}))
    report = select_hard_examples(request)
    valid = _reviews(report, _review("a", "error"))
    invalid = valid.rows[0].model_copy(update={"error_id": ""})
    with pytest.raises(ValueError, match="error_id"):
        evaluate_hard_examples(report, valid.model_copy(update={"rows": (invalid,)}))


def test_report_rejects_contradictory_cross_strategy_identities() -> None:
    """Every occurrence of a crop must refer to the same revision in the shared form."""
    report = _select()
    data = report.model_dump()
    with pytest.raises(ValueError, match="invalid_exclusions"):
        HardExampleReport.model_validate({**data, "exclusions": ()})
    with pytest.raises(ValueError, match="invalid_counts"):
        HardExampleReport.model_validate({**data, "eligible_groups": 2, "eligible_regions": 2})
    first = report.strategies[0]
    stale = first.picks[0].model_copy(update={"content_revision": "0" * 64})
    bad = first.model_copy(update={"picks": (stale, first.picks[1])})
    with pytest.raises(ValueError, match="inconsistent_region"):
        HardExampleReport.model_validate({**data, "strategies": (bad, *report.strategies[1:])})
