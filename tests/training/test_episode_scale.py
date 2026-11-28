# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Generate full-size interval workloads and reproduce independent wall/RSS measurements."""

import argparse
import json
import resource
import sys
from time import perf_counter

from rich.console import Console

from datakeel.core.episode_models import (
    MAX_EPISODES,
    MAX_WITNESSES,
    Episode,
    EpisodeDataset,
    EpisodeTrack,
)
from datakeel.training.episode_audit import audit_episodes


def _fixture(size: int, *, dense: bool) -> EpisodeDataset:
    episodes: list[Episode] = []
    for idx in range(size - 1, -1, -1):
        start = 0 if dense else idx
        track = EpisodeTrack(
            track_id="cam",
            source_id="recording",
            clock_domain="device",
            clock_kind="capture",
            start_tick=str(start),
            end_tick=str(start + 1),
            ticks_per_second="1000",
        )
        episodes.append(
            Episode(episode_id=f"ep-{idx:06}", split=("train", "test")[idx % 2], tracks=(track,))
        )
    return EpisodeDataset(
        dataset_id="bench", source_version="v1", layout="neutral", episodes=tuple(episodes)
    )


def test_dense_pairs_counted_exactly_with_bounded_witnesses() -> None:
    """Ten thousand intervals share one span, yielding 25 million cross-split pairs."""
    result = audit_episodes(_fixture(10_000, dense=True))
    assert (result.overlap_count, result.adjacent_count) == (25_000_000, 0)
    assert result.coverage_complete
    assert result.witnesses_truncated
    assert not result.witness_document.complete
    assert len(result.witness_document.witnesses) == MAX_WITNESSES


def test_dense_independent_splits_still_bound_pair_materialization() -> None:
    """Exercise many distinct split keys at a single start as well as repeated split keys."""
    dataset = _fixture(10_000, dense=True)
    episodes = tuple(ep.model_copy(update={"split": ep.episode_id}) for ep in dataset.episodes)
    result = audit_episodes(dataset.model_copy(update={"episodes": episodes}))
    assert result.overlap_count == 49_995_000
    assert len(result.references) == MAX_WITNESSES


def test_maximum_episode_count_is_fully_scanned() -> None:
    """Count every boundary of a contiguous alternating-split trajectory at the ceiling."""
    result = audit_episodes(_fixture(MAX_EPISODES, dense=False))
    assert result.comparable_tracks == MAX_EPISODES
    assert (result.overlap_count, result.adjacent_count) == (0, MAX_EPISODES - 1)
    assert result.coverage_complete
    assert result.witnesses_truncated
    assert len(result.witness_document.witnesses) == MAX_WITNESSES


def _benchmark() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("size", type=int, choices=(50_000, 100_000))
    size = parser.parse_args().size
    start = perf_counter()
    dataset = _fixture(size, dense=False)
    generated = perf_counter()
    result = audit_episodes(dataset)
    finished = perf_counter()
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    rss_mib = rss / (1024**2 if sys.platform == "darwin" else 1024)
    Console().print(
        json.dumps(
            {
                "episodes": size,
                "overlap": result.overlap_count,
                "adjacent": result.adjacent_count,
                "fixture_seconds": round(generated - start, 4),
                "scan_seconds": round(finished - generated, 4),
                "peak_process_mib": round(rss_mib, 2),
            }
        ),
        soft_wrap=True,
    )


if __name__ == "__main__":
    _benchmark()
