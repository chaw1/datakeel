# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Estimate signed offsets only from explicitly paired, monotone capture anchors."""

from __future__ import annotations

from collections import Counter
from itertools import pairwise
from typing import TYPE_CHECKING, Literal

from datakeel.core.episode_models import MAX_WITNESSES
from datakeel.training.episode_report import CameraAlignment, CameraReport, ClockIssue

if TYPE_CHECKING:
    from datakeel.core.episode_models import CameraPair, Episode, EpisodeDataset

_MIN_ANCHORS = 2


type _Issue = Literal["clock_reset", "duplicate_pulse_tick"]


def _check_order(issues: dict[str, _Issue], name: str, previous: str, current: str) -> None:
    delta = int(current) - int(previous)
    if delta < 0:
        issues[name] = "clock_reset"
    elif delta == 0:
        issues.setdefault(name, "duplicate_pulse_tick")


def clock_issues(episode: Episode) -> tuple[ClockIssue, ...]:
    """Distinguish declared or observed resets from ambiguous duplicate observations."""
    issues: dict[str, _Issue] = {
        track.track_id: "clock_reset" for track in episode.tracks if track.clock_reset
    }
    for pair in episode.camera_pairs:
        for left, right in pairwise(pair.pulses):
            _check_order(issues, pair.reference_track, left.reference_tick, right.reference_tick)
            _check_order(issues, pair.target_track, left.target_tick, right.target_tick)
    return tuple(ClockIssue(track_id=name, reason=issue) for name, issue in issues.items())


def _half_tick(double_ticks: int) -> str:
    """Render an integer or half tick without rounding an absolute or signed offset."""
    whole, half = divmod(abs(double_ticks), 2)
    return ("-" if double_ticks < 0 else "") + str(whole) + (".5" if half else "")


def _offset_metrics(pairs: CameraPair) -> tuple[str, str, str]:
    offsets = sorted(int(p.target_tick) - int(p.reference_tick) for p in pairs.pulses)
    count = len(offsets)
    median_doubled = offsets[(count - 1) // 2] + offsets[count // 2]
    residuals = sorted(abs(2 * item - median_doubled) for item in offsets)
    return (
        _half_tick(median_doubled),
        _half_tick(residuals[(95 * count - 1) // 100]),
        _half_tick(residuals[(99 * count - 1) // 100]),
    )


def _measure(episode: Episode, pair: CameraPair, issues: dict[str, _Issue]) -> CameraAlignment:
    tracks = {track.track_id: track for track in episode.tracks}
    status = "measured"
    reasons = (issues.get(pair.reference_track), issues.get(pair.target_track))
    if "clock_reset" in reasons:
        status = "clock_reset"
    elif "duplicate_pulse_tick" in reasons:
        status = "duplicate_pulse_tick"
    elif any(
        tracks[name].clock_kind != "capture" for name in (pair.reference_track, pair.target_track)
    ):
        status = "capture_clock_unknown"
    elif len(pair.pulses) < _MIN_ANCHORS:
        status = "insufficient_anchors"
    prefix = CameraAlignment(
        episode_id=episode.episode_id,
        reference_track=pair.reference_track,
        target_track=pair.target_track,
        ticks_per_second=pair.ticks_per_second,
        matched_count=len(pair.pulses),
        status=status,
    )
    if status != "measured":
        return prefix
    offset, p95, p99 = _offset_metrics(pair)
    first, last = pair.pulses[0], pair.pulses[-1]
    return prefix.model_copy(
        update={
            "offset_ticks": offset,
            "p95_abs_residual_ticks": p95,
            "p99_abs_residual_ticks": p99,
            "reference_span_ticks": str(int(last.reference_tick) - int(first.reference_tick)),
            "target_span_ticks": str(int(last.target_tick) - int(first.target_tick)),
        }
    )


def camera_report(dataset: EpisodeDataset) -> CameraReport:
    """Measure each declared correspondence series; keep deterministic bounded detail."""
    statuses: Counter[str] = Counter()
    details: list[CameraAlignment] = []
    for episode in sorted(
        (ep for ep in dataset.episodes if ep.camera_pairs), key=lambda ep: ep.episode_id
    ):
        issues: dict[str, _Issue] = {
            issue.track_id: issue.reason for issue in clock_issues(episode)
        }
        for pair in sorted(episode.camera_pairs, key=lambda p: (p.reference_track, p.target_track)):
            measurement = _measure(episode, pair, issues)
            statuses[measurement.status] += 1
            if len(details) < MAX_WITNESSES:
                details.append(measurement)
    return CameraReport(
        pair_count=statuses.total(),
        status_counts=dict(sorted(statuses.items())),
        details=tuple(details),
        details_truncated=statuses.total() > len(details),
    )
