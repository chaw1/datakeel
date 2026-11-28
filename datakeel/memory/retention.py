# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Versioned, caller-owned retention segments for explicitly classified memories."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import NamedTuple, Self

from pydantic import AwareDatetime, Field, field_validator

from datakeel.core.memory_models import MemoryEntry, MemoryPolicy, MemoryUseScope
from datakeel.core.models import BoundaryModel

_FLOOR = 0.05
_CEILING = 3.0


class RetentionLevel(StrEnum):
    """Select the decay rate of a memory's current segment."""

    EPHEMERAL = "ephemeral"
    STANDARD = "standard"
    DURABLE = "durable"


class _Boundary(NamedTuple):
    lower: RetentionLevel
    upper: RetentionLevel
    promote_strength: float
    minimum_uses: int
    demote_strength: float


_HALF_LIFE_DAYS_V1 = {
    RetentionLevel.EPHEMERAL: 3,
    RetentionLevel.STANDARD: 14,
    RetentionLevel.DURABLE: 60,
}
_BOUNDARIES_V1 = (
    _Boundary(RetentionLevel.EPHEMERAL, RetentionLevel.STANDARD, 1.5, 2, 0.35),
    _Boundary(RetentionLevel.STANDARD, RetentionLevel.DURABLE, 2.0, 5, 0.75),
)


def decayed_strength(
    strength: float, since: datetime, now: datetime, half_life_days: float
) -> float:
    """Apply the legacy exponential decay, clamping elapsed time and the strength floor."""
    days = max(0.0, (now - since).total_seconds() / 86400)
    return max(_FLOOR, strength * 2 ** (-days / half_life_days))


def _as_utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        msg = "Retention requires a timezone-aware clock"
        raise ValueError(msg)
    return value.astimezone(UTC)


class RetentionState(BoundaryModel):
    """Carry one memory's materialized strength, rate version and successful question uses."""

    version: int = Field(default=1, strict=True, ge=1, le=1)
    memory_id: str = Field(min_length=1)
    level: RetentionLevel
    anchored_at: AwareDatetime
    strength: float = Field(ge=_FLOOR, le=_CEILING)
    question_uses: tuple[MemoryUseScope, ...] = ()

    @field_validator("anchored_at")
    @classmethod
    def _utc_anchor(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)

    @field_validator("question_uses")
    @classmethod
    def _unique_scopes(cls, uses: tuple[MemoryUseScope, ...]) -> tuple[MemoryUseScope, ...]:
        if len(set(uses)) != len(uses):
            msg = "A successful root-question use must occur only once per memory"
            raise ValueError(msg)
        return uses

    @classmethod
    def from_entry(
        cls,
        entry: MemoryEntry,
        level: RetentionLevel,
        now: datetime,
        policy: MemoryPolicy | None = None,
    ) -> Self:
        """Start a classified segment after materializing the entry's original decay."""
        since = _as_utc(entry.reinforced_at)
        anchor = max(_as_utc(now), since)
        days = (policy or MemoryPolicy()).half_life_days
        return cls(
            memory_id=entry.id,
            level=level,
            strength=decayed_strength(entry.strength, since, anchor, days),
            anchored_at=anchor,
        )

    def strength_at(self, now: datetime) -> float:
        """Project the current segment without consuming a question or moving its clock."""
        return decayed_strength(
            self.strength, self.anchored_at, _as_utc(now), _HALF_LIFE_DAYS_V1[self.level]
        )

    def transition(self, level: RetentionLevel, now: datetime) -> Self:
        """Close the old segment at its own rate and start the chosen rate at that instant."""
        anchor = max(_as_utc(now), self.anchored_at)
        return self.model_copy(
            update={
                "strength": self.strength_at(anchor),
                "anchored_at": anchor,
                "level": RetentionLevel(level),
            }
        )

    def advance(self, now: datetime) -> Self:
        """Materialize decay and cross any low-strength boundaries at the injected time."""
        state = self.transition(self.level, now)
        level = state.level
        for boundary in reversed(_BOUNDARIES_V1):
            if level == boundary.upper and state.strength <= boundary.demote_strength:
                level = boundary.lower
        return state.model_copy(update={"level": level}) if level != state.level else state

    def record_use(self, scope: MemoryUseScope, now: datetime, *, succeeded: bool) -> Self:
        """Reinforce one new successful root question, with diminishing gain and hysteresis."""
        if not succeeded or scope in self.question_uses:
            return self
        state = self.advance(now)
        uses = (*state.question_uses, scope)
        strength = state.strength + (_CEILING - state.strength) / (4 + len(state.question_uses))
        level = state.level
        for boundary in _BOUNDARIES_V1:
            if (
                level == boundary.lower
                and len(uses) >= boundary.minimum_uses
                and strength >= boundary.promote_strength
            ):
                level = boundary.upper
                break
        return state.model_copy(
            update={"strength": strength, "level": level, "question_uses": uses}
        )
