# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Detailed measurements accompanying the portable episode witness projection."""

from typing import Literal

from datakeel.core.episode_witness import EpisodeWitnessDocument
from datakeel.core.models import BoundaryModel


class WitnessReference(BoundaryModel):
    """Link a projected row back to its episode, assigned split and original clock."""

    witness_id: str
    episode_id: str
    split: str | None
    clock_domain: str | None
    reason: str | None = None


class IntervalReport(BoundaryModel):
    """Count every comparable cross-split track pair, retaining bounded evidence."""

    overlap_count: int
    adjacent_count: int
    comparable_tracks: int
    coverage_complete: bool
    witnesses_truncated: bool
    unknown_reasons: dict[str, int]
    witness_document: EpisodeWitnessDocument
    references: tuple[WitnessReference, ...]


class ClockIssue(BoundaryModel):
    """Identify the clock on which pulse acquisition order became ambiguous."""

    track_id: str
    reason: Literal["clock_reset", "duplicate_pulse_tick"]


class CameraAlignment(BoundaryModel):
    """Report target minus reference ticks on explicitly identified pulse pairs."""

    episode_id: str
    reference_track: str
    target_track: str
    ticks_per_second: str
    matched_count: int
    status: Literal[
        "measured",
        "insufficient_anchors",
        "clock_reset",
        "duplicate_pulse_tick",
        "capture_clock_unknown",
    ]
    offset_ticks: str | None = None
    p95_abs_residual_ticks: str | None = None
    p99_abs_residual_ticks: str | None = None
    reference_span_ticks: str | None = None
    target_span_ticks: str | None = None


class CameraReport(BoundaryModel):
    """Retain bounded camera details with full counts by measurement status."""

    pair_count: int
    status_counts: dict[str, int]
    details: tuple[CameraAlignment, ...]
    details_truncated: bool


class EpisodeQuality(BoundaryModel):
    """Keep explicit denominators for action, ending, calibration and timing evidence."""

    fps: float | None
    action_rows_checked: int
    missing_action_rows: int
    episodes_with_action_counts: int
    termination_counts: dict[str, int]
    calibration_unknown_tracks: int
    calibration_revisions: dict[str, int]


class EpisodeAuditReport(IntervalReport):
    """Combine interval evidence, camera measurements and separately scoped quality facts."""

    layout: str
    precision: str | None
    episode_count: int
    track_count: int
    splits: dict[str, int]
    unassigned_episodes: int
    clock_coverage: dict[str, int]
    quality: EpisodeQuality
    camera_alignment: CameraReport
