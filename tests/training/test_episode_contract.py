# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise the exact public wire shape independently of readers and training rules."""

import json

import pytest
from pydantic import ValidationError

from datakeel.core.episode_models import CameraPair, Episode, EpisodeTrack
from datakeel.core.episode_witness import EpisodeWitness, EpisodeWitnessDocument


def _intersection() -> EpisodeWitness:
    return EpisodeWitness(
        id="row-a",
        pair_id="pair",
        asset_id="clip-a",
        source_id="session",
        track_id="left",
        clock_kind="capture",
        start_tick="9007199254740992",
        end_tick="9007199254740993",
        ticks_per_second="1000000000",
        status="overlap",
    )


def _document() -> EpisodeWitnessDocument:
    left = _intersection()
    right = left.model_copy(update={"id": "row-b", "asset_id": "clip-b"})
    return EpisodeWitnessDocument(
        dataset_id="demo", source_version="v1", witnesses=(left, right), complete=True
    )


def test_exchange_fixture_has_only_frozen_version_one_fields() -> None:
    """A one-nanosecond intersection above the JS safe range survives a JSON round trip."""
    document = _document()
    payload = document.model_dump_json().encode()
    data = json.loads(payload)
    assert set(data) == {"schema_version", "dataset_id", "source_version", "complete", "witnesses"}
    assert data["schema_version"] == "episode-witness-v1"
    assert set(data["witnesses"][0]) == {
        "id",
        "pair_id",
        "asset_id",
        "source_id",
        "track_id",
        "clock_kind",
        "start_tick",
        "end_tick",
        "ticks_per_second",
        "status",
    }
    assert data["witnesses"][0]["end_tick"] == "9007199254740993"
    assert EpisodeWitnessDocument.read_bound(payload, dataset_id="demo", source_version="v1") == (
        document
    )
    with pytest.raises(ValidationError, match="frozen"):
        document.complete = False  # type: ignore[misc]  # Exercise the runtime wire contract.


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("start_tick", 10),
        ("start_tick", "+10"),
        ("start_tick", "1.0"),
        ("start_tick", "00"),
        ("ticks_per_second", "0"),
        ("ticks_per_second", "-1"),
        ("end_tick", "9007199254740992"),
        ("end_tick", None),
        ("clock_kind", "logical"),
        ("status", "adjacent"),
        ("status", "unknown"),
        ("pair_id", None),
        ("start_tick", "9" * 82),
        ("expression", "unused"),
    ],
)
def test_malformed_wire_evidence_is_rejected(key: str, value: object) -> None:
    """Reject ambiguous clocks, fabricated unknown coordinates and lossy numeric tick types."""
    with pytest.raises(ValidationError):
        EpisodeWitness.model_validate(_intersection().model_dump() | {key: value})


@pytest.mark.parametrize("mutation", ["duplicate", "missing", "different", "overflow"])
def test_invalid_pairs_or_witness_overflow_are_rejected(mutation: str) -> None:
    """Every association needs both immutable rows of the same measurement."""
    document = _document().model_dump()
    left, right = document["witnesses"]
    changes = {
        "duplicate": [left, left],
        "missing": [left],
        "different": [left, {**right, "end_tick": "9007199254740994"}],
        "overflow": [left] * 257,
    }
    with pytest.raises(ValidationError):
        EpisodeWitnessDocument.model_validate({**document, "witnesses": changes[mutation]})


@pytest.mark.parametrize("revision", ["other_dataset", "other_version", "no_schema"])
def test_import_checks_the_selected_dataset_and_version(revision: str) -> None:
    """Exact revision binding and an explicit wire discriminator precede reuse."""
    data = _document().model_dump(mode="json")
    if revision == "no_schema":
        del data["schema_version"]
    with pytest.raises(ValueError, match="version"):
        EpisodeWitnessDocument.read_bound(
            json.dumps(data).encode(),
            dataset_id="other" if revision == "other_dataset" else "demo",
            source_version="other" if revision == "other_version" else "v1",
        )


def test_missing_coordinates_require_explicit_unknown_and_nulls() -> None:
    """Retain a declared logical clock even when the source and times are unknown."""
    data = _intersection().model_dump() | {
        "status": "unknown",
        "source_id": None,
        "clock_kind": "logical",
        "pair_id": None,
        "start_tick": None,
        "end_tick": None,
        "ticks_per_second": None,
    }
    assert EpisodeWitness.model_validate(data).model_dump() == data
    with pytest.raises(ValidationError):
        EpisodeWitness.model_validate({**data, "start_tick": "0"})


def test_episode_rejects_impossible_action_and_camera_references() -> None:
    """Require checked action denominators and unique pairs pointing to tracks in the episode."""
    with pytest.raises(ValueError, match="action count"):
        Episode(episode_id="a", length=1, missing_actions=2)
    pair = CameraPair(reference_track="cam", target_track="absent", ticks_per_second="1", pulses=())
    with pytest.raises(ValueError, match="known tracks"):
        Episode(episode_id="a", tracks=(EpisodeTrack(track_id="cam"),), camera_pairs=(pair,))


def test_exchange_rejects_ambiguous_version_and_unknown_complete_claim() -> None:
    """Readers of the same bytes must agree on the bound revision and on unknown coverage."""
    doc = _document()
    payload = doc.model_dump_json().replace(
        '"source_version":"v1"', '"source_version":"unrelated","source_version":"v1"'
    )
    with pytest.raises(ValueError, match="Duplicate JSON field"):
        EpisodeWitnessDocument.read_bound(payload.encode(), dataset_id="demo", source_version="v1")
    row = _intersection().model_copy(
        update={
            "pair_id": None,
            "status": "unknown",
            "start_tick": None,
            "end_tick": None,
            "ticks_per_second": None,
        }
    )
    with pytest.raises(ValidationError, match="complete=false"):
        EpisodeWitnessDocument(
            dataset_id="demo", source_version="v1", witnesses=(row,), complete=True
        )


def test_resolved_source_checks_rational_bounds_and_shared_epoch() -> None:
    """A correctly versioned wire document can still exceed an authorized recording interval."""
    doc = _document()
    payload = doc.model_dump_json().encode()
    a, b = doc.witnesses
    track = EpisodeTrack(
        source_id=a.source_id,
        track_id=a.track_id,
        clock_kind=a.clock_kind,
        clock_domain="camera-epoch",
        start_tick="0",
        end_tick="9007200",
        ticks_per_second="1",
    )

    def check(second: EpisodeTrack) -> EpisodeWitnessDocument:
        return EpisodeWitnessDocument.read_bound(
            payload,
            dataset_id=doc.dataset_id,
            source_version=doc.source_version,
            resolved_tracks={a.id: track, b.id: second},
        )

    assert check(track) == doc
    with pytest.raises(ValueError, match="bounds"):
        check(track.model_copy(update={"end_tick": "9007199"}))
    with pytest.raises(ValueError, match="clock domains"):
        check(track.model_copy(update={"clock_domain": "previous-epoch"}))
