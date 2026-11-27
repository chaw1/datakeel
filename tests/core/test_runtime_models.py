# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Checkpoint models remain frozen, primitive and independently allocated."""

import pytest
from pydantic import ValidationError

from datakeel.core.runtime_models import GraphState, WorkflowState


@pytest.mark.parametrize("model", [GraphState, WorkflowState])
def test_checkpoint_state_when_supplied_unknown_fields_or_mutated_rejects_them(
    model: type[GraphState] | type[WorkflowState],
) -> None:
    """Retain strict frozen boundary validation after moving the models."""
    with pytest.raises(ValidationError, match="extra_forbidden"):
        model.model_validate({"credential": "fixture"})
    with pytest.raises(ValidationError, match="frozen_instance"):
        model().plan_id = "changed"


def test_graph_state_when_remembering_keeps_order_and_original_state() -> None:
    """Deduplication preserves first use and copying never changes prior checkpoint state."""
    state = GraphState(used_memory_ids=["first", "second"])
    updated = state.remember(["second", "third", "first"])
    assert updated.used_memory_ids == ["first", "second", "third"]
    assert state.used_memory_ids == ["first", "second"]
    assert GraphState().used_memory_ids == []
    assert GraphState.model_validate_json(updated.model_dump_json()) == updated
    assert WorkflowState().model_dump() == {"step_id": "", "plan_id": "", "next_node": "__end__"}
