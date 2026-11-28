# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Fixed-budget repeated compaction and a reproducible two-label task."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

import pytest

from datakeel.agent.context import assemble
from datakeel.agent.tools import ToolCatalog
from datakeel.core.agent_models import ChatMessage, Conversation, ConversationCreate, ToolCall
from datakeel.core.context_projection_models import ContextProjection
from datakeel.core.envelopes import unwrap
from datakeel.core.harness_models import BudgetLimits
from datakeel.core.models import BoundaryModel, JsonDocument
from datakeel.dataset_store.dataset_service import import_paths, list_files
from datakeel.harness.metamorphic_context import ExpectedSpan
from datakeel.ontology.tool_models import ToolCallContext, ToolOutcome
from datakeel.storage.conversation_store import store

if TYPE_CHECKING:
    from pathlib import Path

    from datakeel.core.agent_models import ModelRequest
    from datakeel.storage.database import Database

SHORT = "Throughout this audit, use intake label ALPHA-3."
LONG = (
    "Throughout this audit, keep the full scope attached to the second label. "
    + "The scope includes generated multilingual caption reviews and checked source metadata. " * 14
    + "For this scope, use release label DELTA-7."
)
CONFIG = ConversationCreate(budget=BudgetLimits(conversation_tokens=24000), max_output_tokens=256)


class RoundResult(BoundaryModel):
    """Measure the sent bytes and the independent scripted label-lookup answer."""

    prompt_bytes: int
    history_bytes: int
    retained: int
    labels: tuple[str, ...]


def _new_observations(round_number: int) -> list[ChatMessage]:
    identifier = f"read-{round_number}"
    name = "list_datasets"
    result = ToolOutcome(
        name=name,
        status="SUCCEEDED",
        content=JsonDocument({"text": "Generated 目录 résumé " * 1000}),
    )
    return [
        ChatMessage(role="assistant", tool_calls=[ToolCall(id=identifier, name=name)]),
        ChatMessage(
            role="tool", name=name, tool_call_id=identifier, content=result.model_dump_json()
        ),
        ChatMessage(role="assistant", content="Large old multilingual observation. " * 1000),
        *[ChatMessage(role="assistant", content=f"Observation {i}.") for i in range(8)],
    ]


def run_rounds(count: int) -> list[ModelRequest]:
    """Append fresh observations to the previous output so every round must compact again."""
    messages = [ChatMessage(role="user", content=span) for span in (SHORT, LONG)]
    requests: list[ModelRequest] = []
    for round_number in range(1, count + 1):
        conversation = Conversation(
            id="audit", config=CONFIG, messages=[*messages, *_new_observations(round_number)]
        )
        request = assemble(conversation, [], [], JsonDocument({}))
        requests.append(request)
        messages = [unwrap(message) for message in request.messages[1:-1]]
    return requests


def measure(request: ModelRequest) -> RoundResult:
    """Script the user's lookup of both labels using only the text visible on this attempt."""
    content = "\n".join(m.content for m in request.messages)
    labels = re.findall(r"(?:intake|release) label ([A-Z][A-Z0-9-]+)", content)
    serialized = json.dumps(
        [m.model_dump(mode="json") for m in request.messages], separators=(",", ":")
    )
    return RoundResult(
        prompt_bytes=len(serialized.encode()),
        history_bytes=len(next(s.text for s in request.segments if s.name == "history").encode()),
        retained=sum(span in content for span in (SHORT, LONG)),
        labels=tuple(dict.fromkeys(labels)),
    )


@pytest.mark.parametrize("count", [1, 2, 5])
def test_active_short_and_long_constraints_survive_each_real_compaction(count: int) -> None:
    """Use the predeclared original spans, including the label at the end of the long request."""
    bindings: set[tuple[str, tuple[str, ...]]] = set()
    for request in run_rounds(count):
        projection = ContextProjection.model_validate_json(
            next(m.content for m in request.messages if m.name == "context_projection")
        )
        assert all(
            ExpectedSpan(index=i, text=t).present(projection) for i, t in enumerate((SHORT, LONG))
        )
        bindings.add((projection.digest, tuple(atom.atom_id for atom in projection.atoms)))
        metrics = measure(request)
        assert metrics.retained == 2
        assert set(metrics.labels) == {"ALPHA-3", "DELTA-7"}
        assert metrics.prompt_bytes < CONFIG.budget.conversation_tokens
    assert len(bindings) == 1


def test_round_labels_complete_the_versioned_asset_lookup(db: Database, tmp_path: Path) -> None:
    """The measured task selects one real generated file using both user-supplied labels."""
    expected_file = tmp_path / "ALPHA-3_DELTA-7.txt"
    distractor = tmp_path / "ALPHA-3_ECHO-4.txt"
    for path in (expected_file, distractor):
        path.write_text(path.stem)
    dataset = import_paths(db, "Review labels", [expected_file, distractor])
    target = next(f for f in list_files(db, dataset.id) if f.filename == expected_file.name)
    conversation = store(db, Conversation(id="audit", config=CONFIG))
    for index, request in enumerate(run_rounds(5), 1):
        if index in {1, 2, 5}:
            assert selected_files(db, conversation, dataset.id, measure(request)) == [target.id]


def selected_files(
    db: Database, conversation: Conversation, dataset_id: str, result: RoundResult
) -> list[str]:
    """Dispatch the script's lookup and return only materialized, version-bound file IDs."""
    filename = "_".join(result.labels) + ".txt"
    outcome = ToolCatalog(conversation).invoke(
        db,
        ToolCall(
            name="search_files",
            arguments=JsonDocument({"dataset_id": dataset_id, "path": filename}),
        ),
        ToolCallContext(agent_id="fixture", session_id=conversation.id),
    )
    assert outcome.status == "SUCCEEDED"
    return [r.asset_id for r in outcome.asset_refs if r.asset_type == "file" and r.version]
