# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise signed pulse measurements and dataset quality denominators."""

import pytest

from datakeel.core.episode_models import (
    CameraPair,
    CameraPulse,
    Episode,
    EpisodeDataset,
    EpisodeTrack,
)
from datakeel.training.episode_audit import audit_episodes


def _track(name: str, *, calibrated: bool = True, capture: bool = True) -> EpisodeTrack:
    return EpisodeTrack(
        source_id="rec1",
        track_id=name,
        clock_domain=name,
        clock_kind="capture" if capture else "logical",
        start_tick="0",
        end_tick="100",
        ticks_per_second="1000",
        calibration="camera-matrix-r2" if calibrated else None,
    )


def _camera_episode(offsets: tuple[int, ...], *, capture: bool = True) -> Episode:
    reference = [2**60 + 10 * idx for idx in range(len(offsets))]
    pair = CameraPair(
        reference_track="a",
        target_track="b",
        ticks_per_second="1000",
        pulses=tuple(
            CameraPulse(reference_tick=str(t), target_tick=str(t + d))
            for t, d in zip(reference, offsets, strict=True)
        ),
    )
    return Episode(
        episode_id="calibration",
        split="train",
        tracks=(_track("a"), _track("b", calibrated=False, capture=capture)),
        camera_pairs=(pair,),
        length=4,
        missing_actions=1,
        termination="truncated",
    )


def _data(*episodes: Episode) -> EpisodeDataset:
    return EpisodeDataset(
        dataset_id="cameras", source_version="r9", layout="neutral", fps=10, episodes=episodes
    )


@pytest.mark.parametrize(
    ("offsets", "median", "tail"),
    [
        ((4, 4, 3, 8), "4", "4"),
        ((-4, -4, -3, -8), "-4", "4"),
        ((-1, -2), "-1.5", "0.5"),
    ],
)
def test_offsets_are_signed_exact_even_at_large_epochs(
    offsets: tuple[int, ...], median: str, tail: str
) -> None:
    """Preserve signed median, nearest-rank residuals and reference span in pair ticks."""
    episode = _camera_episode(offsets)
    result = audit_episodes(_data(episode))
    assert result == audit_episodes(
        _data(episode.model_copy(update={"tracks": tuple(reversed(episode.tracks))}))
    )
    (alignment,) = result.camera_alignment.details
    assert (alignment.reference_track, alignment.target_track, alignment.status) == (
        "a",
        "b",
        "measured",
    )
    assert (
        alignment.offset_ticks,
        alignment.p95_abs_residual_ticks,
        alignment.p99_abs_residual_ticks,
    ) == (median, tail, tail)
    assert alignment.matched_count == len(offsets)
    assert alignment.reference_span_ticks == str(10 * (len(offsets) - 1))


@pytest.mark.parametrize(
    ("offsets", "capture", "reason"),
    [
        ((2,), True, "insufficient_anchors"),
        ((), True, "insufficient_anchors"),
        ((20, 10), True, "duplicate_pulse_tick"),
        ((30, 10), True, "clock_reset"),
        ((2, 2), False, "capture_clock_unknown"),
    ],
)
def test_ambiguous_or_reset_capture_never_gets_an_offset(
    offsets: tuple[int, ...], *, capture: bool, reason: str
) -> None:
    """Leave unmeasurable offsets and tails absent even when pulse references exist."""
    result = audit_episodes(_data(_camera_episode(offsets, capture=capture)))
    (alignment,) = result.camera_alignment.details
    assert (alignment.status, alignment.offset_ticks, alignment.p95_abs_residual_ticks) == (
        reason,
        None,
        None,
    )
    if reason == "clock_reset":
        assert result.unknown_reasons[reason] == 1
    if reason == "duplicate_pulse_tick":
        assert "clock_reset" not in result.unknown_reasons


def test_termination_calibration_and_action_missingness_have_separate_denominators() -> None:
    """Report a truncated episode and unknown action counts independently of overlap."""
    episodes = (
        _camera_episode((1, 1)),
        Episode(episode_id="e2", split="test", termination="terminal", length=5, missing_actions=0),
        Episode(episode_id="e3", termination="invalid"),
        Episode(episode_id="e4", length=16),
    )
    result = audit_episodes(_data(*episodes))
    assert result.quality.fps == 10
    assert (
        result.quality.action_rows_checked,
        result.quality.missing_action_rows,
        result.quality.episodes_with_action_counts,
    ) == (9, 1, 2)
    assert result.quality.termination_counts == {
        "terminal": 1,
        "truncated": 1,
        "invalid": 1,
        "unknown": 1,
    }
    assert result.quality.calibration_unknown_tracks == 1
    assert result.quality.calibration_revisions == {"camera-matrix-r2": 1}
    assert result.clock_coverage == {"capture": 2}
