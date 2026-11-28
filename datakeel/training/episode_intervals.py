# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Sweep exact source-time intervals without materializing the cross-split pair graph."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction
from itertools import groupby, islice
from math import lcm
from typing import TYPE_CHECKING, Literal

from datakeel.core.episode_models import MAX_WITNESSES
from datakeel.core.episode_witness import EpisodeWitness, EpisodeWitnessDocument
from datakeel.training.episode_clocks import clock_issues
from datakeel.training.episode_report import IntervalReport, WitnessReference

if TYPE_CHECKING:
    from collections.abc import Iterator

    from datakeel.core.episode_models import Episode, EpisodeDataset, EpisodeTrack

type _Coordinate = tuple[str, str, str, str]
type _Status = Literal["overlap", "adjacent"]
type _Unknown = tuple[Episode, EpisodeTrack, str]

_PAIR_LIMIT = MAX_WITNESSES // 2
_MIN_SPLITS = 2


@dataclass(frozen=True, slots=True)
class _Span:
    episode: Episode
    track: EpisodeTrack
    split: str
    rate: int
    start: Fraction
    end: Fraction


class _SplitPool:
    """Maintain constant-time opposite-split counts and direct access to their references."""

    def __init__(self) -> None:
        self._splits: dict[str, dict[str, _Span]] = {}
        self.size = 0

    def add(self, span: _Span) -> None:
        self._splits.setdefault(span.split, {})[span.episode.episode_id] = span
        self.size += 1

    def discard(self, span: _Span) -> None:
        members = self._splits[span.split]
        del members[span.episode.episode_id]
        if not members:
            del self._splits[span.split]
        self.size -= 1

    def count_other(self, split: str) -> int:
        return self.size - len(self._splits.get(split, ()))

    def others(self, split: str) -> Iterator[_Span]:
        for key, members in self._splits.items():
            if key != split:
                yield from members.values()


class _Pairs:
    def __init__(self) -> None:
        self.total = 0
        self.examples: list[tuple[_Span, _Span]] = []

    def observe(self, span: _Span, pool: _SplitPool) -> None:
        count = pool.count_other(span.split)
        self.total += count
        remaining = _PAIR_LIMIT - len(self.examples)
        if count and remaining:
            for item in islice(pool.others(span.split), remaining):
                self.examples.append((item, span))


def _sweep(spans: list[_Span], overlaps: _Pairs, adjacent: _Pairs) -> None:
    active = _SplitPool()
    by_end = iter(sorted(spans, key=lambda span: (span.end, span.episode.episode_id)))
    ended = next(by_end, None)
    spans.sort(key=lambda span: (span.start, span.episode.episode_id))
    for time, starts in groupby(spans, key=lambda span: span.start):
        touching = _SplitPool()
        while ended is not None and ended.end <= time:
            active.discard(ended)
            if ended.end == time:
                touching.add(ended)
            ended = next(by_end, None)
        for span in starts:
            adjacent.observe(span, touching)
            overlaps.observe(span, active)
            active.add(span)


def _coordinate(track: EpisodeTrack, episode: Episode) -> _Coordinate:
    # Never transfer reset evidence between tracks whose source or domain is absent.
    if track.source_id is None or track.clock_domain is None:
        return ("", track.track_id, episode.episode_id, track.clock_kind)
    return (track.source_id, track.track_id, track.clock_domain, track.clock_kind)


def _unsafe_coordinates(dataset: EpisodeDataset) -> set[_Coordinate]:
    # Episode order is not acquisition order. A reused clock identity with a reset
    # cannot distinguish its epochs until the producer declares separate domains.
    unsafe: set[_Coordinate] = set()
    for episode in dataset.episodes:
        resets = {
            issue.track_id for issue in clock_issues(episode) if issue.reason == "clock_reset"
        }
        if resets:
            unsafe.update(
                _coordinate(track, episode) for track in episode.tracks if track.track_id in resets
            )
    return unsafe


def _unavailable(episode: Episode, track: EpisodeTrack, *, reset: bool) -> str | None:
    if reset:
        return "clock_reset"
    if track.clock_kind == "logical":
        return "logical_clock"
    if track.clock_kind == "unknown":
        return "unknown_clock"
    return _missing_coordinate(episode, track)


def _missing_coordinate(episode: Episode, track: EpisodeTrack) -> str | None:
    if track.source_id is None:
        return "unknown_source"
    if track.clock_domain is None:
        return "unknown_clock_domain"
    if track.start_tick is None:
        return "missing_interval"
    if episode.split is None:
        return "unassigned_split"
    return None


class _Index:
    def __init__(self, dataset: EpisodeDataset) -> None:
        self.groups: dict[_Coordinate, list[_Span]] = defaultdict(list)
        self.unknown: list[_Unknown] = []
        self.unknown_count = 0
        self.reasons: Counter[str] = Counter()
        splits = {episode.split for episode in dataset.episodes if episode.split is not None}
        if len(splits) < _MIN_SPLITS:
            self.reasons["insufficient_splits"] = 1
        unsafe = _unsafe_coordinates(dataset)
        for episode in sorted(dataset.episodes, key=lambda ep: ep.episode_id):
            if not episode.tracks:
                self.reasons["no_tracks"] += 1
            for track in sorted(episode.tracks, key=lambda item: item.track_id):
                self._index(episode, track, reset=_coordinate(track, episode) in unsafe)

    def _index(self, episode: Episode, track: EpisodeTrack, *, reset: bool) -> None:
        reason = _unavailable(episode, track, reset=reset)
        if reason:
            self.reasons[reason] += 1
            self.unknown_count += 1
            if len(self.unknown) < MAX_WITNESSES:
                self.unknown.append((episode, track, reason))
            return
        # The eligibility checks and EpisodeTrack's all-or-none coordinate contract hold here.
        rate = int(track.ticks_per_second or "")
        span = _Span(
            episode,
            track,
            episode.split or "",
            rate,
            Fraction(int(track.start_tick or ""), rate),
            Fraction(int(track.end_tick or ""), rate),
        )
        self.groups[_coordinate(track, episode)].append(span)


def _incompatible_pairs(groups: dict[_Coordinate, list[_Span]]) -> int:
    """Count cross-split pairs on the same source track but in distinct clock domains."""
    count = 0
    # Coordinate sort puts all domains of one physical track next to each other.
    for _, keys in groupby(sorted(groups), key=lambda key: key[:2]):
        previous_splits: Counter[str] = Counter()
        previous_size = 0
        for key in keys:
            spans = groups[key]
            splits = Counter(span.split for span in spans)
            count += sum(
                size * (previous_size - previous_splits[name]) for name, size in splits.items()
            )
            previous_splits.update(splits)
            previous_size += len(spans)
    return count


class _Evidence:
    def __init__(self) -> None:
        self.rows: list[EpisodeWitness] = []
        self.refs: list[WitnessReference] = []

    def _append(
        self, episode: Episode, track: EpisodeTrack, row: EpisodeWitness, reason: str | None = None
    ) -> None:
        self.rows.append(row)
        self.refs.append(
            WitnessReference(
                witness_id=row.id,
                episode_id=episode.episode_id,
                split=episode.split,
                clock_domain=track.clock_domain,
                reason=reason,
            )
        )

    def pairs(self, pairs: _Pairs, status: _Status) -> None:
        capacity = (MAX_WITNESSES - len(self.rows)) // 2
        for left, right in pairs.examples[:capacity]:
            rate = lcm(left.rate, right.rate)
            start = str(int(max(left.start, right.start) * rate))
            end = str(int(min(left.end, right.end) * rate))
            pair_id = f"p{len(self.rows) // 2 + 1}"
            for span in (left, right):
                row = EpisodeWitness(
                    id=f"w{len(self.rows) + 1}",
                    pair_id=pair_id,
                    asset_id=span.track.asset_id or span.episode.episode_id,
                    source_id=span.track.source_id,
                    track_id=span.track.track_id,
                    clock_kind=span.track.clock_kind,
                    start_tick=start,
                    end_tick=end,
                    ticks_per_second=str(rate),
                    status=status,
                )
                self._append(span.episode, span.track, row)

    def unknown(self, rows: list[_Unknown]) -> None:
        for episode, track, reason in rows[: MAX_WITNESSES - len(self.rows)]:
            row = EpisodeWitness(
                id=f"w{len(self.rows) + 1}",
                pair_id=None,
                asset_id=track.asset_id or episode.episode_id,
                source_id=track.source_id,
                track_id=track.track_id,
                clock_kind=track.clock_kind,
                start_tick=None,
                end_tick=None,
                ticks_per_second=None,
                status="unknown",
            )
            self._append(episode, track, row, reason)


def scan_intervals(dataset: EpisodeDataset) -> IntervalReport:
    """Count pairs on shared source/track/domain/kind and emit reproducible bounded rows."""
    index = _Index(dataset)
    overlaps, adjacent = _Pairs(), _Pairs()
    for coordinate in sorted(index.groups):
        _sweep(index.groups[coordinate], overlaps, adjacent)
    if incompatible := _incompatible_pairs(index.groups):
        index.reasons["incompatible_clock_pairs"] = incompatible
    evidence = _Evidence()
    evidence.pairs(overlaps, "overlap")
    evidence.pairs(adjacent, "adjacent")
    evidence.unknown(index.unknown)
    truncated = 2 * (overlaps.total + adjacent.total) + index.unknown_count > len(evidence.rows)
    return IntervalReport(
        overlap_count=overlaps.total,
        adjacent_count=adjacent.total,
        comparable_tracks=sum(map(len, index.groups.values())),
        coverage_complete=not index.reasons,
        witnesses_truncated=truncated,
        unknown_reasons=dict(sorted(index.reasons.items())),
        witness_document=EpisodeWitnessDocument(
            dataset_id=dataset.dataset_id,
            source_version=dataset.source_version,
            witnesses=tuple(evidence.rows),
            complete=not (index.reasons or truncated),
        ),
        references=tuple(evidence.refs),
    )
