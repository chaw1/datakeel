# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise bounded curation against measured edges and the final retained caption set."""

import json
from collections import Counter
from hashlib import sha256
from itertools import combinations

import pytest
from pydantic import ValidationError

from datakeel.core.models import FileItem
from datakeel.core.review_batch_models import (
    CaptionRecord,
    CaptionVerdict,
    RetainedCaptionRequest,
    ReviewBatch,
    ReviewBatchProjection,
    SimilarityEdge,
)
from datakeel.core.training_models import SplitRatios, SplitRequest, TrainingSample
from datakeel.training.leakage import signal_pairs
from datakeel.training.review_batches import (
    build_review_batches,
    compare_review_batches,
    evaluate_retained_captions,
)
from datakeel.training.splitting import split_samples


def _image_sample(asset_id: str, image_hash: int) -> TrainingSample:
    return TrainingSample(
        file=FileItem(id=asset_id, filename=asset_id, path="unused", sha256=asset_id),
        image_hash=image_hash,
    )


def _dense_edges(asset_ids: tuple[str, ...]) -> tuple[SimilarityEdge, ...]:
    return tuple(
        SimilarityEdge(source_id=left, target_id=right, kind="text", score=0.8)
        for left, right in combinations(asset_ids, 2)
    )


def test_dhash_chain_preserves_direct_evidence_and_split_exclusion() -> None:
    """A-B and B-C pass the threshold, while A-C is outside the measured radius."""
    samples = tuple(
        _image_sample(asset_id, value)
        for asset_id, value in (("a", 0), ("b", 1), ("c", 3), ("z", (1 << 64) - 1))
    )
    request = SplitRequest(
        name="chain", image_threshold=1, ratios=SplitRatios(train=0.5, val=0.25, test=0.25)
    )
    edges = tuple(
        SimilarityEdge(
            source_id=samples[left].file.id,
            target_id=samples[right].file.id,
            kind="dhash",
            score=1 - distance / 64,
        )
        for left, right, kind, distance, _detail in signal_pairs(samples, request)
        if kind == "image"
    )
    assert [(edge.source_id, edge.target_id) for edge in edges] == [("a", "b"), ("b", "c")]
    asset_ids = tuple(sample.file.id for sample in samples)
    comparison = compare_review_batches(iter(edges), max_cluster_size=2, asset_ids=asset_ids)
    projection = comparison.projection
    assert comparison.complete_exclusion_components == (("a", "b", "c"), ("z",))
    assert [batch.asset_ids for batch in projection.batches] == [("a", "b"), ("c",), ("z",)]
    assert projection.batches[0].observed_edges == (edges[0],)
    assert [item.edge for item in projection.skipped_bridges] == [edges[1]]
    assert build_review_batches(edges, 3).batches[0].observed_edges == edges
    assignments = {member.sample_id: member.split for member in split_samples(samples, request)}
    assert assignments["a"] == assignments["b"] == assignments["c"] != assignments["z"]


def test_false_bridge_joins_full_components_and_is_audited_with_its_multiplicity() -> None:
    """A low-confidence observation cannot silently join two fully booked review batches."""
    left, right = ("a", "b", "c", "d"), ("w", "x", "y", "z")
    internals = _dense_edges(left) + _dense_edges(right)
    false_bridge = SimilarityEdge(source_id="b", target_id="z", kind="dhash", score=0.2)
    caption = SimilarityEdge(source_id="z", target_id="b", kind="caption", score=0.1)
    comparison = compare_review_batches([caption, false_bridge, *internals, false_bridge], 4)
    assert comparison.complete_exclusion_components == (left + right,)
    projection = comparison.projection
    assert [batch.asset_ids for batch in projection.batches] == [left, right]
    assert [batch.observed_edges for batch in projection.batches] == [
        _dense_edges(left),
        _dense_edges(right),
    ]
    assert [item.edge for item in projection.skipped_bridges] == [
        false_bridge,
        false_bridge,
        caption,
    ]
    assert [(item.source_size, item.target_size) for item in projection.skipped_bridges] == [
        (4, 4),
        (4, 4),
        (4, 4),
    ]
    assert projection.review_pair_count == 12


def test_bridge_sizes_record_the_attempt_before_later_growth() -> None:
    """The endpoint sizes at rejection may differ from the final batch sizes."""
    before = _dense_edges(("a", "b", "c")) + _dense_edges(("x", "y"))
    bridge = SimilarityEdge(source_id="y", target_id="b", kind="text", score=0.2)
    later = SimilarityEdge(source_id="x", target_id="z", kind="text", score=0.1)
    projection = build_review_batches((*before, bridge, later), 4)
    assert [len(batch.asset_ids) for batch in projection.batches] == [3, 3]
    (skipped,) = projection.skipped_bridges
    assert (skipped.source_size, skipped.target_size) == (2, 3)


def test_ties_and_input_permutations_give_the_same_edge_order_and_batches() -> None:
    """Score precedes endpoint order; multiple signal kinds have a reproducible final tie."""
    duplicates = (
        SimilarityEdge(source_id="a", target_id="c", kind="caption", score=0.7),
        SimilarityEdge(source_id="a", target_id="c", kind="text", score=0.7),
    )
    early = SimilarityEdge(source_id="z", target_id="q", kind="exact", score=1)
    bridges = (
        SimilarityEdge(source_id="a", target_id="d", kind="text", score=0.7),
        SimilarityEdge(source_id="b", target_id="c", kind="text", score=0.7),
        SimilarityEdge(source_id="q", target_id="r", kind="dhash", score=0.4),
    )
    edges = (bridges[0], duplicates[1], bridges[2], duplicates[0], bridges[1], early)
    projection = build_review_batches(edges, 2)
    assert projection == build_review_batches(reversed(edges), 2)
    assert projection == build_review_batches((*edges[2:], *edges[:2]), 2)
    assert projection.batches[0].asset_ids == ("a", "c")
    assert projection.batches[0].observed_edges == duplicates
    assert [item.edge for item in projection.skipped_bridges] == list(bridges)


@pytest.mark.parametrize("cap", [1, 2, 3, 4, 8, 9])
def test_dense_graph_counts_all_work_and_accounts_for_every_observation(cap: int) -> None:
    """Every comparison and every original observation belongs to exactly one output bucket."""
    asset_ids = tuple("abcdefgh")
    edges = _dense_edges(asset_ids)
    projection = build_review_batches(reversed(edges), cap)
    pairs = {pair for batch in projection.batches for pair in combinations(batch.asset_ids, 2)}
    assert all(len(batch.asset_ids) <= cap for batch in projection.batches)
    assert sum(batch.pair_count for batch in projection.batches) == len(pairs)
    assert 2 * projection.review_pair_count == 2 * len(pairs) <= len(asset_ids) * (cap - 1)
    assert Counter(
        edge for batch in projection.batches for edge in batch.observed_edges
    ) == Counter(edge for edge in edges if (edge.source_id, edge.target_id) in pairs)
    assert Counter(item.edge for item in projection.skipped_bridges) == Counter(
        edge for edge in edges if (edge.source_id, edge.target_id) not in pairs
    )


def test_no_edges_preserves_explicit_isolates_and_has_zero_work() -> None:
    """Vertices listed without evidence still appear as review and exclusion singletons."""
    assert build_review_batches(()).batches == ()
    comparison = compare_review_batches((), 1, asset_ids=("z", "a"))
    assert comparison.complete_exclusion_components == (("a",), ("z",))
    assert [batch.asset_ids for batch in comparison.projection.batches] == [("a",), ("z",)]
    assert comparison.projection.review_pair_count == 0
    assert not comparison.projection.skipped_bridges


@pytest.mark.parametrize("cap", [0, -1, True, 1.5])
def test_invalid_caps_fail_even_for_empty_graphs(cap: int) -> None:
    """The cost bound requires a strictly positive integer cap at both entry points."""
    for project in (build_review_batches, compare_review_batches):
        with pytest.raises(ValueError, match="positive integer"):
            project((), cap)


def test_blank_isolated_asset_id_is_rejected() -> None:
    """Explicit isolated nodes use the same identity contract as edge endpoints."""
    with pytest.raises(ValueError, match="nonblank"):
        build_review_batches((), asset_ids=("  ",))


def test_single_string_cannot_be_interpreted_as_an_iterable_of_asset_ids() -> None:
    """A single asset name must never generate one isolated vertex per character."""
    for project in (build_review_batches, compare_review_batches):
        with pytest.raises(TypeError, match=r"(?i)asset"):
            project((), asset_ids="photo")


@pytest.mark.parametrize("cap", [1, 2])
def test_signed_zero_score_ties_serialize_identically_in_both_input_orders(cap: int) -> None:
    """Equivalent zero scores have a stable wire representation inside and across batches."""
    edges = tuple(
        SimilarityEdge(source_id="a", target_id="b", kind="text", score=score)
        for score in (-0.0, 0.0)
    )
    forward = build_review_batches(edges, cap).model_dump_json()
    backward = build_review_batches(reversed(edges), cap).model_dump_json()
    assert forward == backward


def test_imported_batch_rejects_duplicate_assets_and_external_observations() -> None:
    """A batch contains distinct assets and both endpoints of each included observation."""
    edge = SimilarityEdge(source_id="a", target_id="b", kind="dhash", score=0.9)
    with pytest.raises(ValidationError):
        ReviewBatch(asset_ids=("a", "b", "a"), observed_edges=(edge,))
    payload = {"asset_ids": ["a"], "observed_edges": [edge.model_dump()]}
    with pytest.raises(ValidationError):
        ReviewBatch.model_validate_json(json.dumps(payload))


def test_imported_projection_rejects_overlapping_and_over_cap_batches() -> None:
    """A partition cannot double-count one asset or exceed its declared review limit."""
    left = ReviewBatch(asset_ids=("a", "b"), observed_edges=_dense_edges(("a", "b")))
    right = ReviewBatch(asset_ids=("b", "c"), observed_edges=_dense_edges(("b", "c")))
    with pytest.raises(ValidationError):
        ReviewBatchProjection(max_cluster_size=2, batches=(left, right), skipped_bridges=())
    with pytest.raises(ValidationError):
        ReviewBatchProjection(max_cluster_size=1, batches=(left,), skipped_bridges=())


@pytest.mark.parametrize(("target", "left_size", "right_size"), [("b", 2, 1), ("x", 1, 1)])
def test_imported_projection_rejects_a_forged_bridge(
    target: str, left_size: int, right_size: int
) -> None:
    """Only cross-batch observations whose recorded join was over cap can be skipped."""
    batches = tuple(
        ReviewBatch(asset_ids=ids, observed_edges=_dense_edges(ids))
        for ids in (("a", "b"), ("x", "y"))
    )
    edge = SimilarityEdge(source_id="a", target_id=target, kind="dhash", score=0.2)
    bridge = {"edge": edge.model_dump(), "source_size": left_size, "target_size": right_size}
    payload = {
        "max_cluster_size": 2,
        "batches": [batch.model_dump(round_trip=True) for batch in batches],
        "skipped_bridges": [bridge],
    }
    with pytest.raises(ValidationError):
        ReviewBatchProjection.model_validate_json(json.dumps(payload))


def _caption(asset_id: str, caption: str, pixels: bytes | None = b"red") -> CaptionRecord:
    return CaptionRecord(
        asset_id=asset_id,
        caption=caption,
        pixel_sha256=None if pixels is None else sha256(pixels).hexdigest(),
    )


def test_identical_pixels_with_independent_captions_retain_both_facts() -> None:
    """The second description adds a count that an exact image duplicate cannot preserve."""
    retained = _caption("keep", "A train reaches the station.")
    removed = _caption("drop", "Three passengers hold umbrellas.")
    request = RetainedCaptionRequest(retained=(retained,), removed=(removed,))
    report = evaluate_retained_captions(request)
    assert [(item.removed, item.status) for item in report.findings] == [(removed, "unresolved")]
    assert report.recommend_keep_ids == ("drop",)
    verdict = CaptionVerdict(
        removed=removed, retained=retained, source="human", status="complementary"
    )
    judged = evaluate_retained_captions(
        RetainedCaptionRequest(retained=(retained,), removed=(removed,), verdicts=(verdict,))
    )
    assert [(item.status, item.retained_id) for item in judged.findings] == [
        ("complementary", "keep")
    ]
    assert judged.recommend_keep_ids == ("drop",)


@pytest.mark.parametrize("other_pixels", [b"blue", None])
def test_recycled_caption_on_unconfirmed_image_cannot_certify_deletion(
    other_pixels: bytes | None,
) -> None:
    """Identical text plus a close dHash can occur across visually distinct assets."""
    retained = _caption("a", "The finish line", b"green")
    removed = _caption("b", "The finish line", other_pixels)
    edges = (
        SimilarityEdge(source_id="a", target_id="b", kind="dhash", score=1),
        SimilarityEdge(source_id="a", target_id="b", kind="caption", score=1),
    )
    assert build_review_batches(edges, 2).batches[0].asset_ids == ("a", "b")
    report = evaluate_retained_captions(
        RetainedCaptionRequest(removed=(removed,), retained=(retained,))
    )
    assert report.findings[0].status == "unresolved"
    assert report.recommend_keep_ids == ("b",)


@pytest.mark.parametrize(
    ("removed_text", "kept_text", "expected"),
    [
        (" Cafe\u0301   open ", "Café open", "redundant"),
        ("A black bird", "A bird", "unresolved"),
        ("3.1 mg", "31 mg", "unresolved"),
        ("2 mW", "2 MW", "unresolved"),
        ("独立标题", "", "unresolved"),
        (" \t", "独立标题", "redundant"),
    ],
)
def test_conservative_normalization_requires_preserving_the_caption(
    removed_text: str, kept_text: str, expected: str
) -> None:
    """Only canonical Unicode and whitespace differences disappear from nonempty captions."""
    removed, kept = _caption("drop", removed_text), _caption("keep", kept_text)
    report = evaluate_retained_captions(
        RetainedCaptionRequest(removed=(removed,), retained=(kept,))
    )
    assert report.findings[0].status == expected
    assert report.recommend_keep_ids == (() if expected == "redundant" else ("drop",))


def test_replay_matches_a_surviving_record_in_the_final_set() -> None:
    """A removed row is covered by a specific kept row while its unmatched peer stays visible."""
    lost = _caption("lost", "Two people hold blue umbrellas")
    covered = _caption("covered", "The band has three singers.")
    first, second = _caption("k1", ""), _caption("k2", "Three vocalists perform together.")
    verdict = CaptionVerdict(removed=covered, retained=second, source="replay", status="redundant")
    request = RetainedCaptionRequest(
        removed=(lost, covered), retained=(first, second), verdicts=(verdict,)
    )
    reversed_request = RetainedCaptionRequest(
        removed=(covered, lost), retained=(second, first), verdicts=(verdict,)
    )
    report = evaluate_retained_captions(request)
    assert report == evaluate_retained_captions(reversed_request)
    assert {item.removed.asset_id: item.status for item in report.findings} == {
        "covered": "redundant",
        "lost": "unresolved",
    }
    assert next(item.retained_id for item in report.findings if item.removed == covered) == "k2"
    assert report.recommend_keep_ids == ("lost",)


def test_mismatch_verdict_takes_priority_over_equal_pixels_and_literal_text() -> None:
    """A human can flag a miscaptioned pair even when literal comparison would pass."""
    removed, retained = _caption("r", "Lighthouse"), _caption("k", "Lighthouse")
    verdict = CaptionVerdict(removed=removed, retained=retained, source="human", status="mismatch")
    report = evaluate_retained_captions(
        RetainedCaptionRequest(removed=(removed,), retained=(retained,), verdicts=(verdict,))
    )
    assert report.findings[0].status == "mismatch"
    assert report.recommend_keep_ids == ("r",)


def test_negative_pair_judgment_still_allows_an_independent_exact_witness() -> None:
    """An unresolved decision is scoped to one pair; a second surviving copy covers the fact."""
    removed = _caption("r", "Valley in winter")
    first, second = _caption("k1", removed.caption), _caption("k2", removed.caption)
    verdict = CaptionVerdict(removed=removed, retained=first, source="replay", status="unresolved")
    single = RetainedCaptionRequest(removed=(removed,), retained=(first,), verdicts=(verdict,))
    one_report = evaluate_retained_captions(single)
    assert (one_report.findings[0].status, one_report.findings[0].basis) == ("unresolved", "replay")
    assert one_report.recommend_keep_ids == ("r",)
    expanded = RetainedCaptionRequest(
        removed=(removed,), retained=(first, second), verdicts=(verdict,)
    )
    (finding,) = evaluate_retained_captions(expanded).findings
    assert (finding.status, finding.retained_id, finding.basis) == (
        "redundant",
        "k2",
        "identical_pixels_and_caption",
    )


def test_removed_duplicates_cannot_witness_each_other_when_retained_set_is_empty() -> None:
    """Deleting all copies of the same information leaves no witness for either instance."""
    removed = (_caption("b", "Open at noon"), _caption("a", "Open at noon"))
    report = evaluate_retained_captions(RetainedCaptionRequest(removed=removed, retained=()))
    assert [(item.status, item.retained_id) for item in report.findings] == [
        ("unresolved", None),
        ("unresolved", None),
    ]
    assert report.recommend_keep_ids == ("a", "b")


@pytest.mark.parametrize(
    "defect", ["stale text", "changed pixels", "reversed", "unknown", "duplicate"]
)
def test_pair_verdicts_must_match_the_exact_direction_and_frozen_records(defect: str) -> None:
    """A replay decision is bound to one removed record and its surviving witness."""
    removed, kept = _caption("r", "Flooded road"), _caption("k", "Water covers the road")
    left, right = removed, kept
    if defect == "stale text":
        left = _caption("r", "Clear road")
    elif defect == "changed pixels":
        right = _caption("k", kept.caption, b"new pixels")
    elif defect == "reversed":
        left, right = kept, removed
    elif defect == "unknown":
        right = _caption("elsewhere", kept.caption)
    verdict = CaptionVerdict(removed=left, retained=right, status="redundant", source="replay")
    verdicts = (verdict, verdict) if defect == "duplicate" else (verdict,)
    with pytest.raises(ValidationError):
        RetainedCaptionRequest(removed=(removed,), retained=(kept,), verdicts=verdicts)


def test_overlapping_and_duplicate_record_ids_are_rejected() -> None:
    """An asset cannot be a witness for its own removal or appear under conflicting captions."""
    row, other = _caption("x", "Green bus"), _caption("x", "Yellow bus")
    for removed, kept in (((row,), (other,)), ((row, other), ()), ((), (row, other))):
        with pytest.raises(ValidationError):
            RetainedCaptionRequest(removed=removed, retained=kept)


@pytest.mark.parametrize("change", ["removed witness", "blank caption"])
def test_unchecked_copy_cannot_claim_coverage_without_a_surviving_caption(change: str) -> None:
    """Changing a proposal or its nested verdicts still requires evidence of coverage."""
    removed, kept = _caption("r", "Two cyclists"), _caption("k", "A pair of cyclists")
    verdict = CaptionVerdict(removed=removed, retained=kept, status="redundant", source="human")
    request = RetainedCaptionRequest(removed=(removed,), retained=(kept,), verdicts=(verdict,))
    if change == "removed witness":
        stale = request.model_copy(update={"retained": ()})
    else:
        blank = kept.model_copy(update={"caption": ""})
        changed_verdict = verdict.model_copy(update={"retained": blank})
        stale = request.model_copy(update={"retained": (blank,), "verdicts": (changed_verdict,)})
    with pytest.raises(ValueError, match=r"(?i)(verdict|witness|retained)"):
        evaluate_retained_captions(stale)


def test_redundant_verdict_cannot_preserve_nonempty_text_in_a_blank_record() -> None:
    """An imported label cannot override the absence of any surviving caption."""
    with pytest.raises(ValidationError):
        CaptionVerdict(
            removed=_caption("d", "Six cyclists"),
            retained=_caption("k", "  "),
            source="human",
            status="redundant",
        )


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("kind", "identity"),
        ("target_id", "a"),
        ("source_id", " "),
        ("score", float("nan")),
        ("score", float("inf")),
        ("score", -0.1),
        ("score", 1.1),
        ("unknown_field", 1),
    ],
)
def test_invalid_observation_payloads_fail_validation(key: str, value: object) -> None:
    """Reject out-of-domain evidence, nonfinite order keys and unrecognized fields."""
    payload = {"source_id": "a", "target_id": "b", "kind": "exact", "score": 1.0}
    with pytest.raises(ValidationError):
        SimilarityEdge.model_validate({**payload, key: value})


def test_observation_and_nested_caption_snapshots_are_frozen() -> None:
    """Inputs and imported replay judgments preserve their original evidence."""
    edge = SimilarityEdge(source_id="a", target_id="b", kind="text", score=0.5)
    removed = _caption("a", "Blue balloon")
    verdict = CaptionVerdict(
        removed=removed, retained=_caption("b", "Blue balloon"), source="replay", status="redundant"
    )
    with pytest.raises(ValidationError):
        edge.score = 1.0
    with pytest.raises(ValidationError):
        verdict.removed.caption = "Red balloon"
    assert CaptionVerdict.model_validate_json(verdict.model_dump_json()) == verdict
