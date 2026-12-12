# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Check cross-row production evidence in an offline selection request."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datakeel.core.hard_example_models import HardExampleRow, RegionBox


def validate_region_origins(rows: tuple[HardExampleRow, ...]) -> None:
    """Require each task, revision and proposal to refer to one immutable source."""
    samples: dict[str, str] = {}
    revisions: dict[str, tuple[str, str | None]] = {}
    proposals: dict[tuple[str, str | None], RegionBox] = {}
    for row in rows:
        origin = row.origin
        if origin is None:
            continue
        if samples.setdefault(origin.task_id, row.sample_id) != row.sample_id:
            message = "hard_example_ambiguous_task"
            raise ValueError(message)
        if origin.revision_id is None:
            continue
        evidence = (origin.task_id, origin.pool_digest)
        if revisions.setdefault(origin.revision_id, evidence) != evidence:
            message = "hard_example_ambiguous_revision"
            raise ValueError(message)
        key = (origin.revision_id, origin.candidate_id)
        if proposals.setdefault(key, origin.box) != origin.box:
            message = "hard_example_ambiguous_candidate"
            raise ValueError(message)
