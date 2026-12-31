# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Location-aware errors shared by annotation importers and dataset audits."""

from collections.abc import Sequence

from datakeel.core.errors import ValidationError


class LocatedValidationError(ValidationError):
    """List every invalid input record with its location instead of stopping at the first."""

    SHOWN = 20

    def __init__(self, subject: str, problems: Sequence[str]) -> None:
        """Keep the full list for callers and show a bounded, line-per-record message."""
        self.subject = subject
        self.problems = tuple(problems)
        listed = "\n".join(f"- {item}" for item in self.problems[: self.SHOWN])
        hidden = len(self.problems) - self.SHOWN
        more = f"\n- ... and {hidden} more" if hidden > 0 else ""
        super().__init__(f"{len(self.problems)} {subject}:\n{listed}{more}")
