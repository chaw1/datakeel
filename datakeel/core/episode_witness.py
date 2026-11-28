# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Portable episode-witness-v1 projection with exact rational coordinates."""

import json
from collections import defaultdict
from collections.abc import Mapping
from fractions import Fraction
from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, model_validator

from datakeel.core.episode_models import (
    MAX_DOCUMENT_BYTES,
    MAX_WITNESSES,
    ClockKind,
    EpisodeTrack,
    Identity,
)
from datakeel.core.models import BoundaryModel

# Comparing two input timebases may require their product as the common denominator.
type WitnessTick = Annotated[str, Field(max_length=81, pattern=r"^(0|-?[1-9][0-9]*)$")]
type WitnessTimebase = Annotated[str, Field(max_length=80, pattern=r"^[1-9][0-9]*$")]
type WitnessStatus = Literal["overlap", "adjacent", "unknown"]


class EpisodeWitness(BoundaryModel):
    """Identify one side of a shared half-open intersection or an uncheckable track."""

    id: Identity
    pair_id: Identity | None
    asset_id: Identity
    source_id: Identity | None
    track_id: Identity
    clock_kind: ClockKind
    start_tick: WitnessTick | None
    end_tick: WitnessTick | None
    ticks_per_second: WitnessTimebase | None
    status: WitnessStatus

    @model_validator(mode="after")
    def validate_measurement(self) -> Self:
        """Reserve an empty span for adjacency and null coordinates for unknowns."""
        coordinates = (self.start_tick, self.end_tick, self.ticks_per_second)
        if self.status == "unknown":
            if self.pair_id is not None or any(value is not None for value in coordinates):
                message = "Unknown witnesses require a null pair and null coordinates"
                raise ValueError(message)
            return self
        if (
            self.clock_kind not in {"capture", "container"}
            or not self.source_id
            or not self.pair_id
        ):
            message = "Comparable witnesses require a source, physical clock and pair identity"
            raise ValueError(message)
        if self.start_tick is None or self.end_tick is None or self.ticks_per_second is None:
            message = "Comparable witnesses require three exact coordinates"
            raise ValueError(message)
        duration = int(self.end_tick) - int(self.start_tick)
        if duration < 0 or (duration == 0) != (self.status == "adjacent"):
            message = "Witness interval is inconsistent with its status"
            raise ValueError(message)
        return self


def _check_bounds(row: EpisodeWitness, track: EpisodeTrack) -> None:
    if (row.track_id, row.source_id, row.clock_kind) != (
        track.track_id,
        track.source_id,
        track.clock_kind,
    ) or (track.asset_id is not None and row.asset_id != track.asset_id):
        message = "Witness identity differs from the resolved source track"
        raise ValueError(message)
    if row.status == "unknown":
        return
    if track.clock_reset or track.clock_domain is None or track.start_tick is None:
        message = "Witness requires a comparable source track"
        raise ValueError(message)
    # Both models validate their three coordinates as one unit.
    rate = int(track.ticks_per_second or "")
    wire_rate = int(row.ticks_per_second or "")
    start = Fraction(int(row.start_tick or ""), wire_rate)
    end = Fraction(int(row.end_tick or ""), wire_rate)
    lower = Fraction(int(track.start_tick), rate)
    upper = Fraction(int(track.end_tick or ""), rate)
    if start < lower or end > upper:
        message = "Witness interval exceeds source track bounds"
        raise ValueError(message)


def _same_measurement(left: EpisodeWitness, right: EpisodeWitness) -> bool:
    return (
        left.status == right.status
        and left.source_id == right.source_id
        and left.track_id == right.track_id
        and left.clock_kind == right.clock_kind
        and left.start_tick == right.start_tick
        and left.end_tick == right.end_tick
        and left.ticks_per_second == right.ticks_per_second
    )


def _unique_keys(items: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(items)
    if len(fields) != len(items):
        message = "Duplicate JSON field in witness document"
        raise ValueError(message)
    return fields


class EpisodeWitnessDocument(BoundaryModel):
    """Freeze a bounded UI exchange document for one dataset and revision."""

    schema_version: Literal["episode-witness-v1"] = "episode-witness-v1"
    dataset_id: Identity
    source_version: Identity
    witnesses: tuple[EpisodeWitness, ...] = Field(max_length=MAX_WITNESSES)
    complete: StrictBool

    @model_validator(mode="after")
    def validate_pairs(self) -> Self:
        """Require unique row IDs and two mutually consistent rows for each pair."""
        if len({row.id for row in self.witnesses}) != len(self.witnesses):
            message = "Duplicate witness id"
            raise ValueError(message)
        if self.complete and any(row.status == "unknown" for row in self.witnesses):
            message = "Unknown witness coverage requires complete=false"
            raise ValueError(message)
        pairs: defaultdict[str, list[EpisodeWitness]] = defaultdict(list)
        for row in self.witnesses:
            if row.pair_id is not None:
                pairs[row.pair_id].append(row)
        for rows in pairs.values():
            if len(rows) != 2 or not _same_measurement(*rows):  # noqa: PLR2004
                message = "Each witness pair must contain both sides of the same measurement"
                raise ValueError(message)
        return self

    @classmethod
    def read_bound(
        cls,
        payload: bytes,
        *,
        dataset_id: str,
        source_version: str,
        resolved_tracks: Mapping[str, EpisodeTrack] | None = None,
    ) -> Self:
        """Bind a document to a revision and optionally verify each row's resolved track bounds."""
        if len(payload) > MAX_DOCUMENT_BYTES:
            message = "Episode witness document exceeds the byte limit"
            raise ValueError(message)
        try:
            value: object = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique_keys)
        except RecursionError as error:
            message = "Episode witness document exceeds the nesting limit"
            raise ValueError(message) from error
        document = cls.model_validate(value)
        if "schema_version" not in document.model_fields_set:
            message = "External witness document requires an explicit schema_version"
            raise ValueError(message)
        if (document.dataset_id, document.source_version) != (dataset_id, source_version):
            message = "Witness dataset or source version differs from the selected version"
            raise ValueError(message)
        if resolved_tracks is not None:
            document.verify_tracks(resolved_tracks)
        return document

    def verify_tracks(self, tracks: Mapping[str, EpisodeTrack]) -> None:
        """Check resolved source tracks, indexed by witness row ID, in the selected version."""
        domains: dict[str, str | None] = {}
        for row in self.witnesses:
            track = tracks.get(row.id)
            if track is None:
                message = "Missing resolved track for witness row"
                raise ValueError(message)
            _check_bounds(row, track)
            if row.pair_id is not None and (
                domains.setdefault(row.pair_id, track.clock_domain) != track.clock_domain
            ):
                message = "Witness pair spans different clock domains"
                raise ValueError(message)
