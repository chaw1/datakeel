# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise persisted statistical artifacts and their frozen protocol boundaries."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal, localcontext
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from datakeel.core.routing_calibration_models import (
    CalibrationObservation,
    ConformalTable,
    EscalationPolicy,
    IsotonicTable,
    ReplayInput,
    RoutingContext,
    TierReplay,
    TierSpec,
    TierThreshold,
    TopTwoSignal,
)
from datakeel.harness.routing_calibration_artifacts import (
    artifact_digest,
    dump_artifact,
    is_current,
    load_artifact,
)

if TYPE_CHECKING:
    from datakeel.core.routing_calibration_models import CalibrationArtifact

_EXPIRES = datetime(2030, 1, 1, tzinfo=UTC)
_CONTEXT = RoutingContext(
    vocabulary=("分类", "NONE"),
    tiers=(TierSpec(model="small-v1", draws=1), TierSpec(model="strong-v1", draws=1)),
    revision="protocol/v1",
)
_TABLE = IsotonicTable(
    context=_CONTEXT,
    expires_at=_EXPIRES,
    families=("fit",),
    mode="feature_score",
    endpoints=(0.5, 1.0),
    rates=(0.0, 1.0),
)
_THRESHOLD = TierThreshold(n=1, rank=2, alpha=Decimal("0.05"), cutoff=None)
_CONFORMAL = ConformalTable(
    context=_CONTEXT,
    expires_at=_EXPIRES,
    families=("fit",),
    thresholds=(_THRESHOLD,) * 2,
)
_POLICY = EscalationPolicy(table=_TABLE, families=("tuning",), max_accepted_error=0.1)
_TIER = TierReplay(prediction="分类", samples=("分类",), cost=Decimal("0.02"))
_REPLAY = ReplayInput(context=_CONTEXT, tiers=(_TIER, _TIER))


@pytest.mark.parametrize("artifact", [_TABLE, _POLICY, _CONFORMAL])
def test_yaml12_json_round_trip_preserves_digest_and_kind(artifact: CalibrationArtifact) -> None:
    """A persisted artifact compares equal and pins the same checksum after reformatting."""
    document = dump_artifact(artifact)
    # Compact/reorder the displayed fields without changing their YAML 1.2 JSON-profile values.
    reformatted = json.dumps(json.loads(document), sort_keys=True, ensure_ascii=True)
    restored = load_artifact(reformatted, expected_digest=artifact_digest(artifact))
    assert restored == artifact
    assert dump_artifact(restored) == document


def test_corrupted_and_substituted_artifacts_fail_integrity_check() -> None:
    """Detect payload corruption, checksum edits and replacement of a pinned artifact."""
    original = dump_artifact(_TABLE)
    digest = artifact_digest(_TABLE)
    for changed in (
        original.replace("small-v1", "small-v2"),
        original.replace(digest, "0" * 64),
    ):
        with pytest.raises(ValueError, match="SHA-256"):
            load_artifact(changed)
    with pytest.raises(ValueError, match="SHA-256"):
        load_artifact(dump_artifact(_POLICY), expected_digest=digest)


def test_envelope_rejects_duplicate_keys_unknown_fields_and_versions() -> None:
    """Every reader sees one unambiguous schema and one interpretation of each key."""
    document = dump_artifact(_TABLE)
    with pytest.raises(ValueError, match="Duplicate"):
        load_artifact(document.replace('"version": 1', '"version": 1, "version": 1'))
    for field in (
        '"version": 2',
        '"version": true',
        '"version": 1.0',
        '"version": 1, "other": true',
    ):
        with pytest.raises(ValidationError):
            load_artifact(document.replace('"version": 1', field))
    with pytest.raises(ValidationError, match="version"):
        load_artifact(document.replace('"version": 1,', ""))


@pytest.mark.parametrize(
    ("endpoints", "rates"),
    [
        ((), ()),
        ((0.1,), (0.1, 0.2)),
        ((0.9, 0.1), (0.1, 0.9)),
        ((0.1, 0.1), (0.1, 0.2)),
        ((0.1, 0.8), (0.8, 0.2)),
        ((0.1,), (float("nan"),)),
    ],
)
def test_invalid_breakpoint_table_is_rejected(
    endpoints: tuple[float, ...], rates: tuple[float, ...]
) -> None:
    """Reject ambiguous lookups and tables that cannot represent probabilities."""
    with pytest.raises(ValidationError):
        IsotonicTable.model_validate(_TABLE.model_dump() | {"endpoints": endpoints, "rates": rates})


def test_table_and_observation_protocols_are_frozen_and_closed() -> None:
    """A source family cannot smuggle gold into the data used for routing."""
    with pytest.raises(ValidationError, match="frozen"):
        _TABLE.mode = "top_two_logprob"
    with pytest.raises(ValidationError, match="Extra"):
        ReplayInput.model_validate(_REPLAY.model_dump() | {"truth": "分类"})
    with pytest.raises(ValidationError, match="Gold label"):
        CalibrationObservation(family="new", truth="novel-workflow", replay=_REPLAY)
    with pytest.raises(ValidationError, match="Field required"):
        CalibrationObservation.model_validate({"family": "new", "replay": _REPLAY})


@pytest.mark.parametrize("vocabulary", [(), ("分类",), ("分类", "NONE", "分类")])
def test_invalid_label_space_is_rejected(vocabulary: tuple[str, ...]) -> None:
    """A frozen protocol includes a single explicit no-route outcome."""
    with pytest.raises(ValidationError):
        RoutingContext.model_validate(_CONTEXT.model_dump() | {"vocabulary": vocabulary})


def test_replay_rejects_unknown_labels_and_changed_draw_count() -> None:
    """A partial or incompatible recording must be repaired before fitting or evaluation."""
    for tier in (
        _TIER.model_copy(update={"prediction": "future"}),
        _TIER.model_copy(update={"samples": ("future",)}),
        _TIER.model_copy(update={"samples": ("分类", "分类")}),
    ):
        with pytest.raises(ValidationError):
            ReplayInput(context=_CONTEXT, tiers=(_TIER, tier))
    with pytest.raises(ValidationError):
        ReplayInput(context=_CONTEXT, tiers=(_TIER,))


@pytest.mark.parametrize("pair", [(-2.0, -1.0), (0.0, -0.7), (0.1, -1.0), (-1.0, float("nan"))])
def test_logprob_signal_requires_physical_token_probabilities(pair: tuple[float, float]) -> None:
    """Misordered or impossible top-two observations cannot seed a genuine UCCI table."""
    with pytest.raises(ValidationError):
        TopTwoSignal(logprobs=(pair,))


def test_conformal_artifact_validates_rank_and_independent_units() -> None:
    """Deserialized thresholds must obey the same finite-sample rules as fitting."""
    for fields in ({"cutoff": 0.0}, {"rank": 1}, {"n": 0}):
        with pytest.raises(ValidationError):
            TierThreshold.model_validate(_THRESHOLD.model_dump() | fields)
    for fields in (
        {"families": ("a", "b")},
        {"families": ("a", "a")},
        {"thresholds": [_THRESHOLD]},
    ):
        with pytest.raises(ValidationError):
            ConformalTable.model_validate(_CONFORMAL.model_dump() | fields)
    inflated = TierThreshold(n=1, alpha=Decimal("0.5"), rank=1, cutoff=0.0)
    with pytest.raises(ValidationError, match="budget"):
        ConformalTable.model_validate(_CONFORMAL.model_dump() | {"thresholds": (inflated,) * 2})


def test_joint_bound_keeps_all_decimal_places_at_low_ambient_precision() -> None:
    """A reported union bound must never be rounded downward by the caller's context."""
    tier = TierThreshold(n=1, alpha=Decimal("0.06789"), rank=2, cutoff=None)
    table = ConformalTable.model_validate(_CONFORMAL.model_dump() | {"thresholds": (tier,) * 2})
    with localcontext() as arithmetic:
        arithmetic.prec = 2
        assert table.joint_error_bound == Decimal("0.13578")


def test_tuning_artifact_rejects_family_leakage() -> None:
    """Loading an otherwise valid threshold cannot reinstate a split with shared families."""
    for families in (("fit",), ("tuning", "tuning")):
        with pytest.raises(ValidationError):
            EscalationPolicy.model_validate(_POLICY.model_dump() | {"families": families})


def test_point_cost_is_part_of_the_batch_total() -> None:
    """A baseline cannot claim a component price above the actual batch bill."""
    with pytest.raises(ValidationError, match="settled batch cost"):
        TierReplay(prediction="分类", samples=("分类",), cost=Decimal(1), point_cost=Decimal(2))


def test_expiry_compares_instants_during_a_clock_change() -> None:
    """The first occurrence of a repeated local hour precedes the second."""
    early = datetime(2025, 11, 2, 1, 30, tzinfo=ZoneInfo("America/New_York"), fold=0)
    late = early.replace(fold=1)
    assert is_current(late, early)
    assert not is_current(early, late)
    assert not is_current(late, late)
