# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Version-scoped episode identities and exact clock coordinates for offline audits."""

from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, model_validator

from datakeel.core.models import BoundaryModel

MAX_EPISODES = 100_000
MAX_TRACKS = 16
MAX_DOCUMENT_BYTES = 16 * 1024 * 1024
MAX_WITNESSES = 256

type Identity = Annotated[str, Field(min_length=1, max_length=1024, pattern=r"\S")]
type Tick = Annotated[str, Field(max_length=40, pattern=r"^(0|-?[1-9][0-9]*)$")]
type Timebase = Annotated[str, Field(max_length=39, pattern=r"^[1-9][0-9]*$")]
type ClockKind = Literal["capture", "container", "logical", "unknown"]
type Count = Annotated[int, Field(ge=0, strict=True)]


class EpisodeTrack(BoundaryModel):
    """Describe one original time span, its clock domain and calibration revision."""

    track_id: Identity
    asset_id: Identity | None = None
    source_id: Identity | None = None
    clock_domain: Identity | None = None
    clock_kind: ClockKind = "unknown"
    start_tick: Tick | None = None
    end_tick: Tick | None = None
    ticks_per_second: Timebase | None = None
    clock_reset: StrictBool = False
    calibration: Identity | None = None

    @model_validator(mode="after")
    def validate_interval(self) -> Self:
        """Accept a positive-duration half-open span or three absent coordinates."""
        if self.start_tick is None and self.end_tick is None and self.ticks_per_second is None:
            return self
        if self.start_tick is None or self.end_tick is None or self.ticks_per_second is None:
            message = "An episode interval requires both ticks and a positive timebase"
            raise ValueError(message)
        if int(self.start_tick) >= int(self.end_tick):
            message = "Episode interval requires start_tick < end_tick"
            raise ValueError(message)
        return self


class CameraPulse(BoundaryModel):
    """A confirmed pair of independently identified pulses in acquisition order."""

    reference_tick: Tick
    target_tick: Tick


class CameraPair(BoundaryModel):
    """Pair two named cameras using confirmed pulse correspondences in one tick unit."""

    reference_track: Identity
    target_track: Identity
    ticks_per_second: Timebase
    pulses: tuple[CameraPulse, ...] = Field(max_length=4096)


class Episode(BoundaryModel):
    """Carry one version-local episode and its declared track and frame observations."""

    episode_id: Identity
    split: Identity | None = None
    tracks: tuple[EpisodeTrack, ...] = Field(default=(), max_length=MAX_TRACKS)
    length: int | None = Field(default=None, gt=0, strict=True)
    missing_actions: Count | None = None
    termination: Literal["terminal", "truncated", "invalid", "unknown"] = "unknown"
    camera_pairs: tuple[CameraPair, ...] = Field(default=(), max_length=120)

    @model_validator(mode="after")
    def validate_references(self) -> Self:
        """Keep track identities, camera directions and action denominators unambiguous."""
        tracks = {track.track_id for track in self.tracks}
        if len(tracks) != len(self.tracks):
            message = "Duplicate track identity in episode"
            raise ValueError(message)
        if self.missing_actions is not None and (
            self.length is None or self.missing_actions > self.length
        ):
            message = "Missing action count requires a length and cannot exceed it"
            raise ValueError(message)
        pairs: set[frozenset[str]] = set()
        for pair in self.camera_pairs:
            cameras = frozenset((pair.reference_track, pair.target_track))
            if len(cameras) != 2 or not cameras <= tracks or cameras in pairs:  # noqa: PLR2004
                message = "Camera pairs require two distinct known tracks and a unique pairing"
                raise ValueError(message)
            pairs.add(cameras)
        return self


class EpisodeDataset(BoundaryModel):
    """Bind the complete episode index to a single immutable source revision."""

    dataset_id: Identity
    source_version: Identity
    layout: Literal["neutral", "v2.1", "v3.0"]
    episodes: tuple[Episode, ...] = Field(min_length=1, max_length=MAX_EPISODES)
    fps: float | None = Field(default=None, gt=0, allow_inf_nan=False, strict=True)
    precision: Identity | None = None

    @model_validator(mode="after")
    def unique_episodes(self) -> Self:
        """Refuse repeated episode identities across all index shards."""
        if len({episode.episode_id for episode in self.episodes}) != len(self.episodes):
            message = "Duplicate episode identity"
            raise ValueError(message)
        return self
