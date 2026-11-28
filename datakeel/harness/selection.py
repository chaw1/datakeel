# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Select explicit benchmark slices and reject typos before any model invocation."""

from collections.abc import Sequence
from typing import Protocol

from datakeel.core.errors import ValidationError


class TaggedCase(Protocol):
    """Expose stable identity and labels shared by benchmark contracts."""

    @property
    def id(self) -> str:
        """Return the unique case identifier."""
        ...

    @property
    def tags(self) -> tuple[str, ...]:
        """Return the case's explicit labels."""
        ...


def select_cases[T: TaggedCase](
    cases: Sequence[T], case_ids: Sequence[str] = (), tags: Sequence[str] = ()
) -> list[T]:
    """Union repeated IDs/tags within each filter, intersect the two filters."""
    unknown = set(case_ids) - {case.id for case in cases}
    unknown_tags = set(tags) - {tag for case in cases for tag in case.tags}
    if unknown or unknown_tags:
        msg = f"Unknown case IDs: {sorted(unknown)}; unknown tags: {sorted(unknown_tags)}"
        raise ValidationError(msg)
    selected = [
        case
        for case in cases
        if (not case_ids or case.id in case_ids) and (not tags or set(tags).intersection(case.tags))
    ]
    if not selected:
        msg = "No cases match the requested filters"
        raise ValidationError(msg)
    return selected
