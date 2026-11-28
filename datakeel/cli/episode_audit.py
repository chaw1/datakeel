# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Compose confined LeRobot readers and pure interval rules for the offline CLI."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING

from rich.console import Console

from datakeel.delivery.audit_paths import open_source
from datakeel.delivery.episode_native import read_native
from datakeel.delivery.episode_paths import episode_root
from datakeel.delivery.episode_sidecar import read_sidecar
from datakeel.training.episode_audit import audit_episodes

if TYPE_CHECKING:
    import argparse

    from datakeel.training.episode_report import CameraAlignment, EpisodeAuditReport


_TITLE = "# LeRobot episode audit"


def _camera_line(camera: CameraAlignment) -> str:
    prefix = (
        f"- {camera.episode_id} · {camera.target_track} minus {camera.reference_track} · "
        f"{camera.status} · matched {camera.matched_count}"
    )
    if camera.offset_ticks is None:
        return prefix
    return (
        f"{prefix} · offset {camera.offset_ticks} ticks · P95/P99 absolute residual "
        f"{camera.p95_abs_residual_ticks}/{camera.p99_abs_residual_ticks} ticks "
        f"at {camera.ticks_per_second} ticks/s"
    )


def _markdown(report: EpisodeAuditReport, failures: list[str]) -> str:
    document = report.witness_document
    lines = [
        _TITLE,
        "",
        f"Dataset: {document.dataset_id} · Source version: {document.source_version}",
        f"Layout: {report.layout}",
        f"Episodes: {report.episode_count} · Tracks: {report.track_count}",
        f"Cross-split overlap pairs: {report.overlap_count}",
        f"Adjacent pairs: {report.adjacent_count}",
        f"Leakage check coverage: {'complete' if report.coverage_complete else 'incomplete'}",
        f"Witness rows: {len(document.witnesses)} · Truncated: {report.witnesses_truncated}",
    ]
    if report.unknown_reasons:
        lines.append("Coverage details: " + json.dumps(report.unknown_reasons, sort_keys=True))
    quality = report.quality
    lines.extend(
        [
            f"Declared frame rate: {quality.fps if quality.fps is not None else 'unknown'}",
            f"Missing/checked actions: {quality.missing_action_rows}/{quality.action_rows_checked}",
            f"Unknown calibrations: {quality.calibration_unknown_tracks}/{report.track_count}",
            f"Camera pairs with declared anchors: {report.camera_alignment.pair_count}",
        ]
    )
    lines.extend(_camera_line(camera) for camera in report.camera_alignment.details)
    if report.precision:
        lines.append(report.precision)
    if failures:
        lines.append("Gate failures: " + ", ".join(failures))
    refs = {ref.witness_id: ref for ref in report.references}
    for row in document.witnesses:
        span = (
            f"[{row.start_tick},{row.end_tick}) at {row.ticks_per_second} ticks/s"
            if row.start_tick is not None
            else "time unavailable"
        )
        ref = refs[row.id]
        lines.append(
            f"- {row.status} · {ref.episode_id} ({ref.split or 'unassigned'}) · "
            f"{row.track_id} · {row.clock_kind} · {span}"
        )
    return "\n".join(lines) + "\n"


def _write_report(destination: Path, root: Path, markdown: str) -> None:
    parent = episode_root(destination.parent)
    target = parent / destination.name
    if target.is_symlink():
        message = "Episode report destination must not be a symlink"
        raise ValueError(message)
    if parent.is_relative_to(root) and target.exists():
        header = (_TITLE + "\n").encode()
        with open_source(parent, target.name) as stream:
            if stream.read(len(header)) != header:
                message = "Episode report destination would overwrite a dataset file"
                raise ValueError(message)
    with NamedTemporaryFile(dir=parent, delete=False) as staged:
        temporary = Path(staged.name)
        try:
            staged.write(markdown.encode("utf-8"))
            staged.flush()
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)


def dispatch(args: argparse.Namespace) -> None:
    """Emit the detailed report, with the portable witness contract under witness_document."""
    if args.fail_under is not None:
        message = "--fail-under is unsupported for --format lerobot"
        raise ValueError(message)
    root = episode_root(args.path)
    dataset = (
        read_native(root)
        if args.episode_sidecar is None
        else read_sidecar(root, args.episode_sidecar)
    )
    report = audit_episodes(dataset)
    failures: list[str] = []
    if args.fail_on_leakage:
        if report.overlap_count:
            failures.append("cross_split_leakage")
        if not report.coverage_complete:
            failures.append("leakage_check_incomplete")
    markdown = _markdown(report, failures)
    if args.report is not None:
        _write_report(Path(args.report), root, markdown)
    output = markdown
    if args.json_output:
        data = report.model_dump(mode="json")
        data["gate_failures"] = failures
        output = json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
    Console(markup=False, highlight=False, emoji=False, soft_wrap=True).print(output, end="")
    if failures:
        raise SystemExit(1)
