# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Check reuse in a separate task, including citations, revocation and incomplete history."""

from pathlib import Path

import pytest

from datakeel.agent.demo import DemoProvider
from datakeel.agent.service import create_conversation, send_message
from datakeel.core.agent_models import ChatMessage, ConversationCreate, MessageInput, ModelRequest
from datakeel.core.annotation_models import AnnotationBatch, AnnotationRecord, AnnotationSpan
from datakeel.core.annotation_precedents import AnnotationPrecedents
from datakeel.core.annotation_sampling import AnnotationImportRequest
from datakeel.core.errors import NotFoundError
from datakeel.core.models import AssetRef, JsonDocument
from datakeel.dataset_store.dataset_service import list_files
from datakeel.harness.annotation_cases import AnnotationDemoSummary, seed_annotation_qa_demo
from datakeel.ontology.functions import invoke_function
from datakeel.ontology.precedent_demo import respond_precedents
from datakeel.ontology.tool_models import ToolCallContext, ToolOutcome
from datakeel.ontology.tooling import invoke_tool
from datakeel.storage.annotation_store import HISTORY_BATCHES, import_annotations
from datakeel.storage.database import Database
from datakeel.storage.tool_invocations import list_invocations
from tests.assets.entry_helpers import grant, publish, revoke
from tests.production_helpers import production_fixture
from tests.storage.test_production_precedents import (
    box_record,
    save_model_draft,
    submit_human_revision,
)


def _read(db: Database, dataset: str) -> AnnotationPrecedents:
    args = JsonDocument({"dataset_id": dataset, "code": "invalid_span", "limit": 1})
    return AnnotationPrecedents.model_validate(
        invoke_function(db, "annotation_precedents", args).data
    )


def _new_task(db: Database, seed: AnnotationDemoSummary, sample: str, index: int) -> str:
    record = AnnotationRecord(
        sample_id=sample,
        annotator_id="private-reviewer",
        spans=(AnnotationSpan(category="name", start=-2, end=3),),
        text_length=8,
    )
    request = AnnotationImportRequest(
        version_id=seed.version_id,
        batch=AnnotationBatch(
            annotations=(record,), exclusive_label_groups=(("bow_up", "bow_down"),)
        ),
        idempotency_key=f"next-{index}",
    )
    return import_annotations(db, seed.dataset_id, request).id


@pytest.mark.parametrize(
    ("question", "warning"),
    [
        ("这批标注有什么历史人工纠错经验?", "抽检结论只针对旧样本"),
        ("Show human correction precedents", "Inspection applies to the old sample only"),
    ],
)
def test_new_task_discovers_and_cites_an_earlier_rework(
    db: Database, tmp_path: Path, question: str, warning: str
) -> None:
    """No rework link or sample overlap is required between the new task and its evidence."""
    seed = seed_annotation_qa_demo(db, tmp_path)
    first = _read(db, seed.dataset_id).matches[0]
    assert first.timing == "same_rework"
    assert first.inspection_status == "defective"
    sample = next(
        file.id
        for file in list_files(db, seed.dataset_id, seed.version_id)
        if file.id not in {first.sample_id, first.previous_sample_id}
    )
    batch_id = _new_task(db, seed, sample, 0)
    result = _read(db, seed.dataset_id)
    assert result.batch_id == batch_id
    assert not result.automatic_application
    (match,) = result.matches
    assert match.timing == "prior_rework"
    assert match.sample_id == sample
    assert match.previous_finding_id == first.previous_finding_id
    assert match.inspection_ids == first.inspection_ids
    conversation = create_conversation(db, ConversationCreate(dataset_id=seed.dataset_id))
    events = list(
        send_message(db, conversation.id, MessageInput(content=question), provider=DemoProvider())
    )
    assert [e.call.name for e in events if e.call] == ["tool_search", "annotation_precedents"]
    answer = "".join(e.text or "" for e in events if e.event == "text")
    for citation in (
        batch_id,
        sample,
        seed.initial_batch_id,
        seed.reworked_batch_id,
        first.inspection_ids[0],
        "invalid_span",
        warning,
    ):
        assert citation in answer
    assert "private-reviewer" not in answer
    assert _read(db, seed.dataset_id) == result


def test_partial_window_does_not_invent_rework_or_borrow_another_version(
    db: Database, tmp_path: Path
) -> None:
    """A rework without its original batch cannot support a recommendation."""
    seed = seed_annotation_qa_demo(db, tmp_path)
    for i in range(HISTORY_BATCHES - 1):
        _new_task(db, seed, seed.file_id, i)
    result = _read(db, seed.dataset_id)
    assert result.history_truncated
    assert result.status == "no_match"
    assert not result.matches
    with pytest.raises(NotFoundError):
        invoke_function(
            db,
            "annotation_precedents",
            JsonDocument({"dataset_id": seed.dataset_id, "version_id": "missing"}),
        )


def test_cached_example_rechecks_grants_and_keeps_undisplayed_evidence_in_audit_only(
    db: Database, tmp_path: Path
) -> None:
    """Keep audit evidence on both initial requests and replays without exposing extras."""
    seed = seed_annotation_qa_demo(db, tmp_path)
    asset = publish(db, AssetRef(asset_id=seed.dataset_id, version=seed.version_id))
    key = grant(db, asset, "valid", "query")
    assert key
    conversation = create_conversation(db, ConversationCreate(dataset_id=seed.dataset_id))
    context = ToolCallContext(session_id=conversation.id)
    args = JsonDocument({"dataset_id": seed.dataset_id, "limit": 1})

    def read() -> ToolOutcome:
        return invoke_tool(db, "annotation_precedents", args, context, call_id="read-case")

    first = read()
    assert first.status == "SUCCEEDED"
    match = AnnotationPrecedents.model_validate(first.content.root["data"]).matches[0]
    (audit,) = list_invocations(db, conversation.id)
    files = {ref.asset_id for ref in audit.asset_refs if ref.asset_type == "file"}
    hidden = files - {match.sample_id, match.previous_sample_id}
    assert hidden
    for call in (first, read()):
        rendered = call.model_dump_json()
        assert all(sample not in rendered for sample in hidden)
        assert len(rendered.encode()) < 4000
    revoke(db, key)
    denied = read()
    assert denied.status == "FAILED"
    assert match.previous_sample_id not in denied.model_dump_json()


def test_folded_evidence_never_becomes_a_citation() -> None:
    """A context placeholder cannot substitute for a complete tool result."""
    name = "annotation_precedents"
    outcome = ToolOutcome(
        name=name,
        status="SUCCEEDED",
        content=JsonDocument({"data": {"dataset_id": "selected", "folded": True}}),
    )
    tool = ChatMessage(role="tool", name=name, content=outcome.model_dump_json())
    response = respond_precedents(
        ModelRequest(model="fake-script", messages=[tool], tools=[], segments=[]),
        name,
        JsonDocument({"dataset_id": "selected"}),
        [tool],
    )
    assert response
    assert "Could not verify" in response.content


def test_production_question_does_not_use_an_unrelated_dataset_inspection() -> None:
    """A question about model drafts requires a project and a task."""
    response = respond_precedents(
        ModelRequest(model="fake-script", messages=[], tools=[], segments=[]),
        "模型草稿有哪些人工纠错先例",
        JsonDocument({"dataset_id": "selected"}),
        [],
    )
    assert response
    assert not response.tool_calls
    assert "production_precedents" in response.content


def test_agent_finds_signed_edits_from_explicit_project_and_task(db: Database) -> None:
    """A production question cites opposing decisions even without a selected dataset."""
    project, tasks = production_fixture(db, "group", count=4)
    for task, count in zip(tasks[:-1], (2, 0, 1), strict=True):
        save_model_draft(db, task)
        submit_human_revision(db, task, box_record(task, count))
    draft = save_model_draft(db, tasks[-1])
    conversation = create_conversation(db, ConversationCreate())
    question = f"预标注的历史人工纠错 project_id={project.id} task_id={tasks[-1].id}"
    events = list(
        send_message(db, conversation.id, MessageInput(content=question), provider=DemoProvider())
    )
    assert [e.call.name for e in events if e.call] == ["tool_search", "production_precedents"]
    answer = "".join(e.text or "" for e in events if e.event == "text")
    for fact in (draft, "同类数量既有增加也有减少", "人工改动 2 项", "未改动 1 项", "勿直接套用"):
        assert fact in answer
    assert answer.count("审核记录") == 3
