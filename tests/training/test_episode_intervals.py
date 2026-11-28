# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise exact interval relationships, provenance and incomplete coverage."""

from fractions import Fraction
from itertools import combinations, product

import pytest

from datakeel.core.episode_models import Episode, EpisodeDataset, EpisodeTrack
from datakeel.training.episode_audit import audit_episodes


def _track(start: int = 0, end: int = 11, rate: int = 1, **updates: object) -> EpisodeTrack:
    return EpisodeTrack.model_validate(
        {
            "source_id": "A",
            "track_id": "left",
            "clock_domain": "camera-epoch-1",
            "clock_kind": "capture",
            "start_tick": str(start),
            "end_tick": str(end),
            "ticks_per_second": str(rate),
            **updates,
        }
    )


def _episode(name: str, split: str | None, *tracks: EpisodeTrack) -> Episode:
    return Episode(episode_id=name, split=split, tracks=tracks)


def _dataset(*episodes: Episode) -> EpisodeDataset:
    return EpisodeDataset(
        dataset_id="fixture", source_version="r1", layout="neutral", episodes=episodes
    )


def test_exact_intersection_binds_both_episodes_splits_and_assets() -> None:
    """Only the measured 1-tick intersection appears, independently of input order."""
    base = 2**57
    left = _episode("first", "train", _track(base, base + 11, asset_id="mapped1"))
    right = _episode("second", "test", _track(base + 10, base + 20, asset_id="mapped2"))
    result = audit_episodes(_dataset(left, right))
    assert result == audit_episodes(_dataset(right, left))
    assert (result.overlap_count, result.adjacent_count, result.coverage_complete) == (1, 0, True)
    rows = result.witness_document.witnesses
    assert len(rows) == 2
    assert {w.asset_id for w in rows} == {"mapped1", "mapped2"}
    assert len({w.pair_id for w in rows}) == 1
    assert {(w.start_tick, w.end_tick, w.ticks_per_second) for w in rows} == {
        (str(base + 10), str(base + 11), "1")
    }
    assert {(r.episode_id, r.split) for r in result.references} == {
        ("first", "train"),
        ("second", "test"),
    }
    assert {r.witness_id for r in result.references} == {w.id for w in rows}


def test_rational_intersection_and_touching_container_endpoints() -> None:
    """Use exact physical times even with differing integer timebases."""
    common = {"clock_kind": "container", "source_id": "same.mp4", "clock_domain": "PTS"}
    left = _episode("first", "train", _track(0, 161, 10, **common))
    right = _episode("second", "test", _track(16100, 27900, 1000, **common))
    result = audit_episodes(_dataset(left, right))
    assert (result.overlap_count, result.adjacent_count) == (0, 1)
    assert all(
        (w.start_tick, w.end_tick, w.status) == ("16100", "16100", "adjacent")
        for w in result.witness_document.witnesses
    )
    left = _episode("first", "train", _track(0, 2, 3))
    right = _episode("second", "test", _track(1, 2, 2))
    assert {
        (w.start_tick, w.end_tick, w.ticks_per_second)
        for w in audit_episodes(_dataset(left, right)).witness_document.witnesses
    } == {("3", "4", "6")}


@pytest.mark.parametrize(
    ("update", "reason"),
    [
        ({"source_id": None}, "unknown_source"),
        ({"clock_kind": "logical"}, "logical_clock"),
        ({"clock_kind": "unknown"}, "unknown_clock"),
        ({"clock_domain": None}, "unknown_clock_domain"),
        ({"start_tick": None, "end_tick": None, "ticks_per_second": None}, "missing_interval"),
    ],
)
def test_unknowns_preserve_reason_and_never_synthesize_zero(
    update: dict[str, object], reason: str
) -> None:
    """Report each evidence limitation independently of the split or asset reference."""
    result = audit_episodes(
        _dataset(_episode("a", "train", _track()), _episode("b", "test", _track(**update)))
    )
    assert result.unknown_reasons == {reason: 1}
    assert not result.coverage_complete
    assert not result.witness_document.complete
    assert result.overlap_count == 0
    (row,) = result.witness_document.witnesses
    assert row.status == "unknown"
    assert (row.pair_id, row.start_tick, row.end_tick, row.ticks_per_second) == (
        None,
        None,
        None,
        None,
    )


def test_sources_distinct_clocks_reset_and_split_coverage() -> None:
    """Disjoint physical sources pass; reused or unmapped clocks remain uncheckable."""
    left = _episode("a", "train", _track())
    different_source = audit_episodes(_dataset(left, _episode("b", "test", _track(source_id="B"))))
    assert different_source.coverage_complete
    assert different_source.overlap_count == 0
    assert not different_source.witness_document.witnesses
    for update in ({"clock_domain": "another-epoch"}, {"clock_kind": "container"}):
        different_clock = audit_episodes(_dataset(left, _episode("b", "test", _track(**update))))
        assert different_clock.unknown_reasons == {"incompatible_clock_pairs": 1}
        assert (different_clock.overlap_count, different_clock.coverage_complete) == (0, False)
    reset = audit_episodes(
        _dataset(
            left, _episode("b", "train", _track(clock_reset=True)), _episode("c", "test", _track())
        )
    )
    assert (reset.unknown_reasons, reset.overlap_count) == ({"clock_reset": 3}, 0)
    uncovered = audit_episodes(
        _dataset(left, _episode("b", None, _track()), _episode("c", "train"))
    )
    assert uncovered.unknown_reasons == {
        "unassigned_split": 1,
        "no_tracks": 1,
        "insufficient_splits": 1,
    }


def test_aggregate_sweep_agrees_with_exhaustive_small_rational_oracle() -> None:
    """Include nested spans, ties, disjoint coordinates, negative ticks and mixed splits."""
    episodes: list[Episode] = []
    for index, (source, start, length, rate) in enumerate(
        product(("a", "b"), range(-2, 4), (1, 3), (2, 3))
    ):
        track = _track(start, start + length, rate, source_id=source)
        episodes.append(_episode(str(index), ("train", "test", "val")[index % 3], track))
    overlaps = adjacent = 0
    for left, right in combinations(episodes, 2):
        a, b = left.tracks[0], right.tracks[0]
        if left.split == right.split or a.source_id != b.source_id:
            continue
        start = max(Fraction(int(t.start_tick), int(t.ticks_per_second)) for t in (a, b))
        end = min(Fraction(int(t.end_tick), int(t.ticks_per_second)) for t in (a, b))
        overlaps += start < end
        adjacent += start == end
    result = audit_episodes(_dataset(*episodes))
    assert (result.overlap_count, result.adjacent_count) == (overlaps, adjacent)
    assert result == audit_episodes(_dataset(*reversed(episodes)))


def test_unscoped_reset_cannot_relabel_another_unknown_source() -> None:
    """Without a source identity the reset belongs only to its observing episode."""
    a = _episode("a", "train", _track(source_id=None, clock_reset=True))
    b = _episode("b", "test", _track(source_id=None))
    report = audit_episodes(_dataset(a, b))
    assert report.unknown_reasons == {"clock_reset": 1, "unknown_source": 1}
