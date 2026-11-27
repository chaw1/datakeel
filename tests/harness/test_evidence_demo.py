# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Keep the evidence-demo compatibility import and exact query scope."""

from datakeel.agent.evidence_demo import respond_evidence
from datakeel.core.agent_models import ModelRequest
from datakeel.core.models import JsonDocument
from datakeel.evidence.query_models import EvidenceQuery
from datakeel.harness.evidence_demo import respond_evidence as harness_respond_evidence
from datakeel.ontology.models import AssertionFilter


def test_legacy_evidence_import_when_queried_preserves_unknown_and_near_duplicate_scope() -> None:
    """The legacy symbol is the implementation and still returns the original typed filters."""
    assert respond_evidence is harness_respond_evidence
    request = ModelRequest(model="fake-demo", messages=[], tools=[], segments=[])
    response = respond_evidence(
        request, "unknown 行人证据 near duplicate train", JsonDocument({"dataset_id": "data"}), []
    )
    assert response is not None
    assert response.tool_calls[0].name == "query_evidence"
    assert response.tool_calls[0].arguments == JsonDocument(
        EvidenceQuery(
            dataset_id="data",
            split="val",
            has_near_duplicate_in="train",
            page_size=2,
            assertion_filters=[
                AssertionFilter(predicate="mentions", concept="person", value="present"),
                AssertionFilter(
                    predicate="annotated_as",
                    concept="person",
                    value="present",
                    operator="not_exists",
                ),
                AssertionFilter(predicate="label_gap", concept="person", value="unknown"),
            ],
        ).model_dump(mode="json")
    )
    assert respond_evidence(request, "list datasets", JsonDocument({}), []) is None
