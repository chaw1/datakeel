# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Verify neutral revision pins, exact input budgets and confined local reads."""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING

import pytest

from datakeel.core.episode_models import MAX_DOCUMENT_BYTES, MAX_EPISODES, MAX_TRACKS
from datakeel.delivery import episode_sidecar
from datakeel.delivery.episode_sidecar import read_sidecar

if TYPE_CHECKING:
    from pathlib import Path

INDEX = "index.json"
SHARD = "part.json"


def _payload(episodes: list[dict[str, object]], **fields: object) -> bytes:
    data = {
        "schema_version": "episode-shard-v1",
        "dataset_id": "generated",
        "source_version": "revision-a",
        "episodes": episodes,
        **fields,
    }
    return json.dumps(data).encode()


def _ref(path: str, raw: bytes) -> dict[str, str]:
    return {"path": path, "sha256": hashlib.sha256(raw).hexdigest()}


def _index(root: Path, refs: list[dict[str, str]], **fields: object) -> None:
    data = {
        "schema_version": "episode-index-v1",
        "dataset_id": "generated",
        "source_version": "revision-a",
        "shards": refs,
        **fields,
    }
    (root / INDEX).write_text(json.dumps(data))


def _fixture(root: Path, raw: bytes) -> None:
    (root / SHARD).write_bytes(raw)
    _index(root, [_ref(SHARD, raw)])


def test_neutral_index_preserves_observed_clocks_and_revision(tmp_path: Path) -> None:
    """Exact ticks and declared coverage survive the JSON boundary with no native files."""
    raw = _payload(
        [
            {
                "episode_id": "e",
                "split": "train",
                "termination": "truncated",
                "length": 4,
                "missing_actions": 1,
                "tracks": [
                    {
                        "track_id": "left",
                        "source_id": "recording",
                        "clock_domain": "device",
                        "clock_kind": "capture",
                        "start_tick": "9007199254740993",
                        "end_tick": "9007199254740994",
                        "ticks_per_second": "1000000000",
                    }
                ],
            },
        ]
    )
    _fixture(tmp_path, raw)
    _index(tmp_path, [_ref(SHARD, raw)], fps=30)
    dataset = read_sidecar(tmp_path, INDEX)
    assert (dataset.dataset_id, dataset.source_version, dataset.layout, dataset.fps) == (
        "generated",
        "revision-a",
        "neutral",
        30,
    )
    (episode,) = dataset.episodes
    assert episode.tracks[0].start_tick == "9007199254740993"
    assert (episode.length, episode.missing_actions, episode.termination) == (4, 1, "truncated")


@pytest.mark.parametrize("field", ["dataset_id", "source_version"])
def test_even_correct_hash_rejects_shard_from_another_dataset_or_revision(
    tmp_path: Path, field: str
) -> None:
    """A valid shard digest cannot join two different publisher identities."""
    _fixture(tmp_path, _payload([{"episode_id": "e"}], **{field: "another"}))
    with pytest.raises(ValueError, match="differs from index"):
        read_sidecar(tmp_path, INDEX)


def test_shard_pin_covers_exact_file_bytes(tmp_path: Path) -> None:
    """A trailing newline changes the pin even when the JSON values are identical."""
    raw = _payload([{"episode_id": "x"}])
    _fixture(tmp_path, raw)
    (tmp_path / SHARD).write_bytes(raw + b"\n")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        read_sidecar(tmp_path, INDEX)


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        (_payload([{"episode_id": "e"}], schema_version="v0"), "episode-shard-v1"),
        (_payload([{"episode_id": "e"}], extra=True), "Extra inputs"),
        (_payload([]), "at least 1"),
        (_payload([{"episode_id": "e"}]).replace(b'"e"', b'"e","episode_id":"f"'), "Duplicate"),
        (_payload([{"episode_id": "e"}], extra=float("nan")), "finite JSON"),
        (b"[]", "JSON object"),
        (b"[" * 4000 + b"]" * 4000, "nesting limit|JSON object"),
        (b"\xff", "utf-8"),
    ],
    ids=["version", "extra", "empty", "duplicate", "nonfinite", "array", "deep-array", "encoding"],
)
def test_shard_rejects_ambiguous_or_unsupported_document(
    tmp_path: Path, raw: bytes, reason: str
) -> None:
    """The pinned byte string must also decode into one declared schema."""
    _fixture(tmp_path, raw)
    with pytest.raises(ValueError, match=reason):
        read_sidecar(tmp_path, INDEX)


def test_index_rejects_unexpected_version_duplicate_file_and_self_reference(tmp_path: Path) -> None:
    """Validate index identity and file cardinality before following shard references."""
    ref = _ref(SHARD, b"")
    _index(tmp_path, [ref], schema_version="episode-index-v2")
    with pytest.raises(ValueError, match="episode-index-v1"):
        read_sidecar(tmp_path, INDEX)
    for refs in ([ref, ref], [_ref(INDEX, b"")]):
        _index(tmp_path, refs)
        with pytest.raises(ValueError, match="unique and distinct"):
            read_sidecar(tmp_path, INDEX)


def test_cross_shard_duplicate_episode_rejected(tmp_path: Path) -> None:
    """Dataset identity uniqueness spans every shard in the release."""
    raw = _payload([{"episode_id": "repeat"}])
    _fixture(tmp_path, raw)
    (tmp_path / "second.json").write_bytes(raw)
    _index(tmp_path, [_ref(SHARD, raw), _ref("second.json", raw)])
    with pytest.raises(ValueError, match="Duplicate episode"):
        read_sidecar(tmp_path, INDEX)


def test_meta_shard_cannot_open_escape_link_or_network_path(tmp_path: Path) -> None:
    """Confine both manifest selection and the file named by an otherwise valid pin."""
    root = tmp_path / "dataset"
    root.mkdir()
    raw = _payload([{"episode_id": "e"}])
    outside = tmp_path / "outside.json"
    outside.write_bytes(raw)
    (root / SHARD).symlink_to(outside)
    (root / "linked").symlink_to(tmp_path, target_is_directory=True)
    for path in ("../outside.json", str(outside), SHARD, "linked/outside.json", "https://invalid"):
        _index(root, [_ref(path, raw)])
        with pytest.raises((ValueError, OSError)):
            read_sidecar(root, INDEX)
    (root / "linked-index.json").symlink_to(root / INDEX)
    with pytest.raises((ValueError, OSError)):
        read_sidecar(root, "linked-index.json")


def test_exact_document_byte_cap_and_one_byte_overflow(tmp_path: Path) -> None:
    """Read a whole document at 16 MiB and reject any larger document even with a valid pin."""
    raw = _payload([{"episode_id": "fits"}]).ljust(MAX_DOCUMENT_BYTES, b" ")
    _fixture(tmp_path, raw)
    assert read_sidecar(tmp_path, INDEX).episodes[0].episode_id == "fits"
    _fixture(tmp_path, raw + b" ")
    with pytest.raises(ValueError, match="16 MiB"):
        read_sidecar(tmp_path, INDEX)


def test_total_metadata_bytes_include_the_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Changing a combined budget by one byte determines inclusion or a hard failure."""
    raw = _payload([{"episode_id": "fits"}])
    _fixture(tmp_path, raw)
    size = len(raw) + (tmp_path / INDEX).stat().st_size
    monkeypatch.setattr(episode_sidecar, "MAX_TOTAL_BYTES", size)
    assert read_sidecar(tmp_path, INDEX).episodes[0].episode_id == "fits"
    monkeypatch.setattr(episode_sidecar, "MAX_TOTAL_BYTES", size - 1)
    with pytest.raises(ValueError, match="total byte limit"):
        read_sidecar(tmp_path, INDEX)


def test_shard_count_limits_even_a_tiny_index(tmp_path: Path) -> None:
    """Reject excessive fan-out before attempting to read the first file."""
    refs = [_ref(f"{n}.json", b"") for n in range(episode_sidecar.MAX_INDEX_SHARDS + 1)]
    _index(tmp_path, refs)
    with pytest.raises(ValueError, match="256"):
        read_sidecar(tmp_path, INDEX)


def test_track_limit_exactly_sixteen(tmp_path: Path) -> None:
    """The neutral reader propagates the core limit on track declarations per episode."""
    tracks = [{"track_id": str(n)} for n in range(MAX_TRACKS)]
    _fixture(tmp_path, _payload([{"episode_id": "e", "tracks": tracks}]))
    assert len(read_sidecar(tmp_path, INDEX).episodes[0].tracks) == MAX_TRACKS
    tracks.append({"track_id": "another-camera"})
    _fixture(tmp_path, _payload([{"episode_id": "e", "tracks": tracks}]))
    with pytest.raises(ValueError, match="16"):
        read_sidecar(tmp_path, INDEX)


def test_100000_episodes_exact_limit_across_shards(tmp_path: Path) -> None:
    """The reader admits 100,000 actual records and rejects an extra record in the last shard."""
    raw = _payload([{"episode_id": str(n)} for n in range(MAX_EPISODES - 1)])
    (tmp_path / SHARD).write_bytes(raw)
    for count in (1, 2):
        last = _payload([{"episode_id": f"last-{n}"} for n in range(count)])
        (tmp_path / "last.json").write_bytes(last)
        _index(tmp_path, [_ref(SHARD, raw), _ref("last.json", last)])
        if count == 1:
            assert len(read_sidecar(tmp_path, INDEX).episodes) == MAX_EPISODES
        else:
            with pytest.raises(ValueError, match="100000 limit"):
                read_sidecar(tmp_path, INDEX)
