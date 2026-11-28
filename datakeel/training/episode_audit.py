# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Run deterministic episode rules on an already-validated version-bound dataset."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from datakeel.training.episode_clocks import camera_report
from datakeel.training.episode_intervals import scan_intervals
from datakeel.training.episode_report import EpisodeAuditReport, EpisodeQuality

if TYPE_CHECKING:
    from datakeel.core.episode_models import EpisodeDataset


def audit_episodes(dataset: EpisodeDataset) -> EpisodeAuditReport:
    """Audit split leakage, signed camera offsets and declared quality denominators."""
    intervals = scan_intervals(dataset)
    splits: Counter[str] = Counter()
    endings: Counter[str] = Counter()
    clocks: Counter[str] = Counter()
    calibrations: Counter[str] = Counter()
    actions_checked = missing_actions = action_episodes = 0
    for episode in dataset.episodes:
        if episode.split is not None:
            splits[episode.split] += 1
        endings[episode.termination] += 1
        if episode.missing_actions is not None and episode.length is not None:
            actions_checked += episode.length
            missing_actions += episode.missing_actions
            action_episodes += 1
        for track in episode.tracks:
            clocks[track.clock_kind] += 1
            if track.calibration is not None:
                calibrations[track.calibration] += 1
    return EpisodeAuditReport(
        overlap_count=intervals.overlap_count,
        adjacent_count=intervals.adjacent_count,
        comparable_tracks=intervals.comparable_tracks,
        coverage_complete=intervals.coverage_complete,
        witnesses_truncated=intervals.witnesses_truncated,
        unknown_reasons=intervals.unknown_reasons,
        witness_document=intervals.witness_document,
        references=intervals.references,
        layout=dataset.layout,
        precision=dataset.precision,
        episode_count=len(dataset.episodes),
        track_count=clocks.total(),
        splits=dict(sorted(splits.items())),
        unassigned_episodes=len(dataset.episodes) - splits.total(),
        clock_coverage=dict(sorted(clocks.items())),
        quality=EpisodeQuality(
            fps=dataset.fps,
            action_rows_checked=actions_checked,
            missing_action_rows=missing_actions,
            episodes_with_action_counts=action_episodes,
            termination_counts=dict(sorted(endings.items())),
            calibration_unknown_tracks=clocks.total() - calibrations.total(),
            calibration_revisions=dict(sorted(calibrations.items())),
        ),
        camera_alignment=camera_report(dataset),
    )
