# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Framework-free primitive checkpoint state for conversation and workflow graphs."""

from typing import Literal

from pydantic import Field

from datakeel.core.models import BoundaryModel


class GraphState(BoundaryModel):
    """Checkpoint only IDs, JSON strings and primitive counters, never credentials or objects."""

    turn: int = 0
    calls: list[str] = Field(default_factory=list[str])
    events: list[str] = Field(default_factory=list[str])
    used_memory_ids: list[str] = Field(default_factory=list[str])
    guard: str = ""
    plan_id: str = ""
    pending_call: str = ""
    response_has_plan: bool = False
    response_has_tool_result: bool = False
    next_node: Literal["model", "tools", "approval_gate", "__end__"] = "model"

    def remember(self, identifiers: list[str]) -> "GraphState":
        """Copy state with used memory identities deduplicated in first-use order."""
        identifiers = list(dict.fromkeys([*self.used_memory_ids, *identifiers]))
        return self.model_copy(update={"used_memory_ids": identifiers})


class WorkflowState(BoundaryModel):
    """Persist only primitive routing identifiers, never credentials or business objects."""

    step_id: str = ""
    plan_id: str = ""
    next_node: str = "__end__"
