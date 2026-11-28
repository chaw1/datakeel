# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise all three research previews over HTTP using only generated evidence."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from sqlalchemy import event

from datakeel.api.app import create_app
from datakeel.core.annotation_prediction_models import PredictionRankingReport
from datakeel.core.metric_verify_models import MetricVerificationResult, SqlWitness
from datakeel.harness.metric_verify import replay_witness
from tests.asgi_client import TestClient

if TYPE_CHECKING:
    from collections.abc import Iterator

    from datakeel.storage.database import Database

_LABEL = "/api/audits/label-ranking/preview"
_REVIEW = "/api/audits/review-batches/preview"
_METRIC = "/api/audits/metric-verify/preview"


@pytest.fixture
def client(db: Database) -> Iterator[TestClient]:
    """Reject even reads from the application database throughout every preview."""
    app = create_app(db)

    def reject_checkout(*_: object) -> None:
        pytest.fail("Preview touched the workspace database")

    event.listen(db.engine, "checkout", reject_checkout)
    try:
        with TestClient(app) as http:
            yield http
    finally:
        event.remove(db.engine, "checkout", reject_checkout)


def _label_payload(scores: tuple[float, ...], metric: str = "self_confidence") -> dict[str, object]:
    targets = [
        {
            "sample_id": f"photo-{index}",
            "content_revision": f"{index:064x}",
            "group": "coast",
            "observed_label": "land" if index < len(scores) // 2 else "sea",
        }
        for index in range(len(scores))
    ]
    rows = [
        {
            **target,
            "p1": score,
            "predictor_digest": "a" * 64,
            "provenance": "out_of_fold",
            "training_group": "coast",
            "fold_id": f"fold-{index % 2}",
        }
        for index, (score, target) in enumerate(zip(scores, targets, strict=True))
    ]
    return {
        "artifact": {
            "schema_version": "1",
            "class_order": ["land", "sea"],
            "predictor_scope": "group_specific",
            "rows": rows,
        },
        "snapshot": {"samples": targets},
        "policy": {"metric": metric},
    }


@pytest.mark.parametrize("metric", ["self_confidence", "normalized_margin"])
def test_label_preview_ranks_conflicts_under_group_thresholds(
    client: TestClient, metric: str
) -> None:
    """Both ranking methods preserve scores, review order, and the frozen original label."""
    payload = _label_payload((0.125, 0.125, 0.875, 0.75, 0.75, 0.75), metric)
    response = client.post(_LABEL, json=payload)
    assert response.status_code == 200, response.text
    report = PredictionRankingReport.model_validate_json(response.content)
    group = report.groups[0]
    assert (group.group, group.mode) == ("coast", "group_oof")
    assert (group.negative_threshold, group.positive_threshold) == (0.375, 0.75)
    assert report.policy.metric == metric
    highest = report.ranked[0]
    assert (highest.row.sample_id, highest.row.observed_label) == ("photo-2", "land")
    assert (highest.self_confidence, highest.normalized_margin) == (0.125, 0.125)
    assert highest.threshold_conflict
    assert highest.suspicion == 0.875


def test_inverted_class_means_abstain_with_reason(client: TestClient) -> None:
    """Inverted means keep review scores while withholding conflict judgments."""
    response = client.post(_LABEL, json=_label_payload((0.875,) * 3 + (0.125,) * 3))
    assert response.status_code == 200, response.text
    report = PredictionRankingReport.model_validate_json(response.content)
    assert report.groups[0].mode == "insufficient_evidence"
    assert "overlapping_thresholds" in report.groups[0].reasons
    assert len(report.ranked) == 6
    assert all(item.threshold_conflict is None for item in report.ranked)


def _edge(left: str, right: str, score: float) -> dict[str, object]:
    return {"source_id": left, "target_id": right, "kind": "dhash", "score": score}


def test_review_preview_preserves_bridge_and_protects_uncovered_caption(client: TestClient) -> None:
    """The cap splits a review batch while a skipped edge still prevents leakage."""
    bridge = _edge("pier-b", "pier-c", 0.8)
    edges = [bridge, _edge("pier-a", "pier-b", 0.95)]
    captions = {
        "removed": [{"asset_id": "pier-b", "caption": "A gull nests under the pier"}],
        "retained": [{"asset_id": "pier-a", "caption": "A pier at dawn"}],
    }
    response = client.post(
        _REVIEW, json={"edges": edges, "captions": captions, "max_cluster_size": 2}
    )
    assert response.status_code == 200, response.text
    data = response.json()
    projection = data["projection"]
    assert [b["asset_ids"] for b in projection["batches"]] == [["pier-a", "pier-b"], ["pier-c"]]
    assert projection["skipped_bridges"] == [{"edge": bridge, "source_size": 2, "target_size": 1}]
    assert data["complete_exclusion_components"] == [["pier-a", "pier-b", "pier-c"]]
    report = data["caption_report"]
    assert report["findings"][0]["status"] == "unresolved"
    assert report["recommend_keep_ids"] == ["pier-b"]
    without_captions = client.post(_REVIEW, json={"edges": edges})
    assert without_captions.status_code == 200, without_captions.text
    assert without_captions.json()["caption_report"] is None


def _metric_card(aggregation: str, version: int) -> dict[str, object]:
    table = "lab/main/readings"
    return {
        "definition": {
            "id": "sample_total",
            "name": "Sample total",
            "description": "Generated sensor readings",
            "owner": "lab",
            "version": version,
            "measure": {"table": table, "column": f"{table}/value", "aggregation": aggregation},
            "time": {"column": f"{table}/day"},
        }
    }


def _metric_payload() -> dict[str, object]:
    return {
        "metric": _metric_card("sum", 2),
        "query": {"dialect": "sqlite"},
        "profile": {
            "columns": [{"name": "value", "kind": "integer"}, {"name": "day", "kind": "date"}]
        },
        "max_instances": 32,
    }


def _metric_result(document: dict[str, object]) -> MetricVerificationResult:
    encoded = document.pop("witness_json")
    result = MetricVerificationResult.model_validate(document)
    if result.witness:
        assert isinstance(encoded, str)
        assert SqlWitness.model_validate_json(encoded) == result.witness
    else:
        assert encoded is None
    return result


def test_sqlite_verification_agrees_only_within_requested_budget(client: TestClient) -> None:
    """The control uses synthetic native SQLite rows and reports its actual search effort."""
    response = client.post(_METRIC, json={**_metric_payload(), "max_instances": 5})
    assert response.status_code == 200, response.text
    result = _metric_result(response.json())
    assert result.status == "NO_COUNTEREXAMPLE_WITHIN_BUDGET"
    assert result.witness is None
    assert result.db_version
    assert result.scope.dialect == "sqlite"
    assert result.instances == result.scope.max_instances == 5


def test_revision_counterexample_replays_from_http_document(client: TestClient) -> None:
    """Two equal observations distinguish SUM from MAX while every singleton agrees."""
    payload = {**_metric_payload(), "reference_metric": _metric_card("max", 1)}
    payload["profile"] = {
        "columns": [{"name": "value", "kind": "real"}, {"name": "day", "kind": "date"}]
    }
    response = client.post(_METRIC, json=payload)
    assert response.status_code == 200, response.text
    result = _metric_result(response.json())
    assert result.status == "COUNTEREXAMPLE"
    witness = result.witness
    assert witness
    assert witness.difference == "revision"
    assert len(witness.rows) == result.scope.max_rows == 2
    assert witness.actual.rows == [[2]]
    assert witness.expected.rows == [[1]]
    archived = SqlWitness.model_validate_json(response.json()["witness_json"])
    assert isinstance(archived.rows[0][0], float)
    assert replay_witness(archived).status == "COUNTEREXAMPLE"


def test_label_and_edge_input_scale_limits(client: TestClient) -> None:
    """Reject oversized collections even when each individual item is well-formed."""
    assert client.post(_LABEL, json=_label_payload((0.5,) * 2001)).status_code == 422
    edges = [_edge(f"frame-{i}", f"frame-{i + 1}", 0.9) for i in range(2001)]
    assert client.post(_REVIEW, json={"edges": edges}).status_code == 422


@pytest.mark.parametrize(
    "extra",
    [
        {"max_instances": 33},
        {"query": {"dialect": "postgres"}},
        {"max_rows": 3},
        {"limits": {"timeout_ms": 60000}},
        {"query": {"sql": "SELECT 1"}},
        {"profile": {"columns": [{"name": f"col_{i}", "kind": "integer"} for i in range(17)]}},
    ],
)
def test_metric_preview_rejects_unsafe_or_oversized_requests(
    client: TestClient, extra: dict[str, object]
) -> None:
    """Callers can supply a metric and SQLite query choices only within the server's caps."""
    response = client.post(_METRIC, json={**_metric_payload(), **extra})
    assert response.status_code == 422, response.text


def test_chunked_oversized_metric_body_is_rejected_before_decoding(client: TestClient) -> None:
    """Chunked inputs have no trusted Content-Length and must obey the same byte ceiling."""
    chunks = iter((b" " * 16384, b" " * 16384, b"{}"))
    response = client.post(_METRIC, content=chunks, headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    assert "byte limit" in response.json()["detail"]


def test_empty_table_witness_preserves_null_versus_zero(client: TestClient) -> None:
    """An empty table already distinguishes SUM from COUNT and is independently replayable."""
    payload = {**_metric_payload(), "reference_metric": _metric_card("count", 1)}
    response = client.post(_METRIC, json=payload)
    assert response.status_code == 200, response.text
    witness = _metric_result(response.json()).witness
    assert witness is not None
    assert witness.rows == ()
    assert witness.actual.rows == [[None]]
    assert witness.expected.rows == [[0]]
    assert replay_witness(witness).status == "COUNTEREXAMPLE"


def test_rejects_oversized_caption_record_identity(client: TestClient) -> None:
    """Nested caption proposals must use the same bounded identities as similarity edges."""
    captions = {"removed": [], "retained": [{"asset_id": "a" * 257, "caption": "Bird perching"}]}
    response = client.post(_REVIEW, json={"edges": [], "captions": captions})
    assert response.status_code == 422, response.text


def test_lab_openapi_exposes_the_three_typed_preview_routes(client: TestClient) -> None:
    """The read-only lab publishes request and response contracts at its mounted schema."""
    response = client.get("/api/audits/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    assert set(paths) == {route.removeprefix("/api/audits") for route in (_LABEL, _REVIEW, _METRIC)}
    for details in paths.values():
        operation = details["post"]
        assert "$ref" in operation["requestBody"]["content"]["application/json"]["schema"]
        assert "$ref" in operation["responses"]["200"]["content"]["application/json"]["schema"]
