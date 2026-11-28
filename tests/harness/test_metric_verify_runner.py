# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Keep invalid, unsupported, damaged and budget-exhausted evidence inconclusive."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from pydantic import ValidationError

from datakeel.core.errors import ExecutionError
from datakeel.core.metric_models import CompiledQuery, QueryLimits, QueryResult
from datakeel.core.metric_verify_models import FixtureRows, MetricVerificationRequest, SqlWitness
from datakeel.harness import metric_verify
from datakeel.harness.metric_verify_fixture import MetricFixture
from datakeel.metrics.verify_binding import verification_scope

_CORPUS = Path(__file__).parents[1] / "metrics" / "witnesses"


def _saved() -> SqlWitness:
    return SqlWitness.model_validate_json((_CORPUS / "wrong_aggregate.json").read_bytes())


def test_replay_ignores_current_compiler(monkeypatch: pytest.MonkeyPatch) -> None:
    """An archived SQL regression reproduces without its original compiler or a model."""
    monkeypatch.setattr(metric_verify, "compile_metric", None)
    result = metric_verify.replay_witness(_saved())
    assert result.status == "COUNTEREXAMPLE"


def test_replay_checks_scope_fixture_revision_and_outputs() -> None:
    """Independent reconstruction rejects stale identities, modified inputs and invented outputs."""
    witness = _saved()
    query = witness.queries[0]
    altered = (
        {"rows": ()},
        {"scope": witness.scope.model_copy(update={"seed": -10})},
        {"queries": (query.model_copy(update={"metric_version": 0}),)},
        {"actual": QueryResult(columns=["value"], rows=[[1000]])},
        {"difference": "revision"},
        {"queries": (query.model_copy(update={"sql": 'SELECT RANDOM() FROM "main"."events"'}),)},
    )
    for update in altered:
        result = metric_verify.replay_witness(witness.model_copy(update=update))
        assert result.status == "UNRESOLVED", update
        assert result.witness is None


def test_other_database_version_requires_a_fresh_native_observation() -> None:
    """A replay on a new version binds its reproduced witness to the local engine."""
    original = _saved()
    other = "another database version"
    scope = verification_scope(original.request, other)
    older = original.model_copy(update={"db_version": other, "scope": scope})
    result = metric_verify.replay_witness(older)
    assert result.status == "COUNTEREXAMPLE"
    assert result.scope != scope
    assert result.witness is not None
    assert result.witness.db_version == result.db_version


def test_native_truncation_is_unresolved() -> None:
    """A one-row production limit cannot compare a larger population of groups."""
    request = _saved().request
    query = request.query.model_copy(update={"group_by": ["region"]})
    result = metric_verify.verify_metric(
        request.model_copy(update={"query": query, "limits": QueryLimits(max_rows=1)})
    )
    assert result.status == "UNRESOLVED"
    assert "truncated" in str(result.reason)


def test_timeout_is_unresolved_and_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    """A protection limit is a failed attempt even when no result can be fetched."""

    def timeout(*_: object) -> None:
        msg = "Read-only query exceeded its timeout"
        raise ExecutionError(msg)

    monkeypatch.setattr(MetricFixture, "execute", timeout)
    result = metric_verify.verify_metric(_saved().request)
    assert result.status == "UNRESOLVED"
    assert result.instances == 1
    assert result.reason
    assert "timeout" in result.reason


def test_minimization_cannot_exceed_combined_instance_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The runner never presents an unchecked fixture as a minimized witness."""
    witness = _saved()
    request = witness.request.model_copy(update={"max_instances": 1})

    def failing_compiler(*_: object) -> CompiledQuery:
        return witness.queries[0]

    def single_table(_: MetricVerificationRequest) -> Iterator[FixtureRows]:
        yield witness.rows

    monkeypatch.setattr(metric_verify, "compile_metric", failing_compiler)
    monkeypatch.setattr(metric_verify, "candidate_instances", single_table)
    result = metric_verify.verify_metric(request)
    assert result.status == "UNRESOLVED"
    assert result.instances == 1
    assert result.reason
    assert "minimization" in result.reason


def test_profile_limits_extra_fields_and_nonfinite_literals() -> None:
    """Reject unusable request documents before computing a content digest."""
    request = _saved().request
    for override in ({"max_rows": 9}, {"max_instances": 65}, {"url": "absent"}):
        with pytest.raises(ValidationError):
            MetricVerificationRequest.model_validate({**request.model_dump(), **override})
    filters = [{"column": request.metric.definition.measure.column, "value": float("nan")}]
    with pytest.raises(ValidationError, match="finite"):
        MetricVerificationRequest.model_validate(
            {**request.model_dump(), "query": {"filters": filters}}
        )
