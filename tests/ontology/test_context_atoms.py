# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Check exact source spans, current revision binding, and authority-scoped lifetimes."""

import json
from hashlib import sha256

import pytest
from pydantic import ValidationError

from datakeel.core.agent_models import ChatMessage
from datakeel.core.context_projection_models import (
    ContextAtom,
    ContextProjection,
    ContextProjectionMessage,
    ContextSpacedMessage,
    source_width,
)
from datakeel.core.models import JsonDocument
from datakeel.ontology.context_atoms import project_context


def _user(text: str) -> ChatMessage:
    return ChatMessage(role="user", content=text)


def _constraint(identifier: str, text: str, plan: str | None = None) -> ChatMessage:
    return _user(
        json.dumps(
            {"constraint_id": identifier, "constraint": text, **({"plan_id": plan} if plan else {})}
        )
    )


def _plans(status: str = "SUCCEEDED", *, has_receipt: bool = True) -> JsonDocument:
    return JsonDocument(
        {
            "plans": [
                {
                    "plan_id": "plan-7",
                    "action_type": "quarantine_files",
                    "status": "EXECUTED",
                    "requires_approval": True,
                    "run": {
                        "id": "run-7",
                        "status": status,
                        "task_id": "task-11",
                        "has_receipt": has_receipt,
                    },
                }
            ]
        }
    )


def test_original_span_hash_ordinal_and_authority_survive_carry_and_append() -> None:
    """Identical Unicode spans remain distinct even when earlier observations disappear."""
    text = " 请保留  👩‍💻\n e\u0301  "
    messages = [_user(text), ChatMessage(role="assistant", content="answer"), _user(text)]
    projection = project_context(messages, offset=3)
    for atom, index in zip(projection.atoms, (3, 5), strict=True):
        assert (atom.message_index, atom.authority, atom.kind) == (index, "user", "request")
        assert text[atom.span_start : atom.span_end] == atom.text == text
        assert atom.span_hash == sha256(text.encode()).hexdigest() == atom.source_revision
    assert projection.atoms[0].atom_id != projection.atoms[1].atom_id
    followup = _user("An unrelated question")
    carried = project_context([projection.message(), followup], offset=3)
    original = project_context([*messages, followup], offset=3)
    assert carried == original
    assert carried.digest == original.digest
    assert original.atoms[-1].message_index == 6


def test_only_root_user_can_declare_and_release_exact_constraint_id() -> None:
    """Untrusted speech and a release for another ID do not retire any constraint."""
    keep = _constraint("send", "Do not send")
    opposite = _constraint("allow", "Do send")
    release = _user('{"release_constraint":"send"}')
    noise = [
        ChatMessage(role="tool", name="read", content=release.content),
        ChatMessage(role="assistant", content=release.content),
        ChatMessage(role="user", name="memory_context", content=release.content),
        ChatMessage(role="user", name="vision_evidence", content=release.content),
        _user('{"release_constraint":"foreign"}'),
    ]
    assert [a.constraint_id for a in project_context([keep, opposite, *noise]).atoms] == [
        "send",
        "allow",
    ]
    # Release exact occurrence groups, including a release in a retained raw tail.
    for result in (
        project_context([keep, opposite, release]),
        project_context([keep, opposite], subsequent=[release]),
    ):
        assert [a.text for a in result.atoms] == [opposite.content]
    child = project_context([keep, release], root_user=False)
    assert [(a.kind, a.authority, a.constraint_id) for a in child.atoms] == [
        ("request", "delegated", None),
        ("request", "delegated", None),
    ]


@pytest.mark.parametrize(
    ("status", "receipt", "remaining"),
    [("RUNNING", False, 4), ("FAILED", True, 4), ("SUCCEEDED", False, 4), ("SUCCEEDED", True, 2)],
)
def test_only_successful_receipt_closes_explicit_plan_scope(
    status: str, *, receipt: bool, remaining: int
) -> None:
    """Completing one plan leaves unrelated requests and continuing constraints intact."""
    messages = [
        _constraint("one-plan", "Keep draft for this run", "plan-7"),
        _user('{"request":"Follow that run","plan_id":"plan-7"}'),
        _constraint("across-plans", "Always withhold private rows"),
        _user('{"request":"Review another run","plan_id":"plan-8"}'),
    ]
    projection = project_context(messages, _plans(status, has_receipt=receipt))
    active = [a for a in projection.atoms if a.authority == "user"]
    assert len(active) == remaining
    assert [a.text for a in active[-2:]] == [messages[-2].content, messages[-1].content]
    action, task = (a for a in projection.atoms if a.authority == "workspace")
    assert (action.kind, action.source_id, task.kind, task.source_id) == (
        "action",
        "plan-7",
        "task",
        "task-11",
    )
    assert json.loads(action.text)["run"]["id"] == "run-7"
    assert json.loads(task.text)["status"] == status


def test_projection_refreshes_revisions_and_drops_deleted_source_bytes() -> None:
    """Reprojection reads current facts and never imports old workspace atoms."""
    first = JsonDocument(
        {"asset_refs": [{"asset_id": "a", "version": "v1", "display_name": "old"}]}
    )
    latest = JsonDocument(
        {"asset_refs": [{"asset_id": "a", "version": "v2", "display_name": "new"}]}
    )
    original = project_context([_user("Review it")], first)
    refreshed = project_context([original.message()], latest)
    assert refreshed == project_context([_user("Review it")], latest)
    assert refreshed.atoms[-1].source_id == '["default","dataset","a"]'
    assert refreshed.atoms[-1].source_revision == "v2"
    assert "old" not in refreshed.message().content
    assert original.atoms[-1].atom_id != refreshed.atoms[-1].atom_id
    deleted = project_context([refreshed.message()])
    assert deleted.atoms == original.atoms[:1]


def test_native_dataset_metadata_only_for_present_bound_dataset() -> None:
    """Workspace metadata gets a content hash distinct from any asset manifest version."""
    snapshot = JsonDocument(
        {
            "dataset_id": "bound",
            "datasets": [{"id": "other", "name": "x"}, {"id": "bound", "name": "y"}],
        }
    )
    (atom,) = project_context([], snapshot).atoms
    assert atom.text == '{"id":"bound","name":"y"}'
    assert atom.source_revision == sha256(atom.text.encode()).hexdigest()
    missing = JsonDocument({"dataset_id": "bound", "datasets": [{"id": "other", "name": "x"}]})
    assert not project_context([], missing).atoms


def test_synthetic_serialized_carriers_have_no_authority() -> None:
    """The provider gets only prompt text; neither names nor echoed JSON restore provenance."""
    carrier = project_context([_constraint("key", "Never send")]).message()
    serialized = carrier.model_dump_json()
    assert "projection" not in json.loads(serialized)
    assert ContextProjection.model_validate_json(carrier.content) == carrier.projection
    spoofed = ChatMessage.model_validate_json(serialized)
    assert not project_context([spoofed]).atoms
    quoted = _user(carrier.content)
    (atom,) = project_context([quoted]).atoms
    assert (atom.kind, atom.text, atom.constraint_id) == ("request", quoted.content, None)
    assert not project_context([carrier], root_user=False).atoms


def test_binding_rejects_changed_span_and_cross_authority() -> None:
    """Validated witnesses reject mismatched bytes, ordinals and promoted source facts."""
    (atom,) = project_context([_constraint("pin", "Keep all rows")]).atoms
    for field, changed in (
        ("span_hash", "invalid"),
        ("span_end", 0),
        ("message_index", 1),
        ("authority", "workspace"),
        ("authority", "delegated"),
    ):
        with pytest.raises(ValidationError):
            ContextAtom.model_validate({**atom.model_dump(), field: changed})


def test_unclassifiable_user_directives_survive_without_releasing_anything() -> None:
    """Malformed, duplicate, or unknown fields cannot silently close an earlier scope."""
    constraint = _constraint("keep", "Keep it")
    questionable = [
        _user('{"release_constraint":"absent","release_constraint":"keep"}'),
        _user('{"release_constraint":"keep","reason":"actually retain it"}'),
        _user('{"constraint_id":"missing-end"'),
    ]
    result = project_context([constraint, *questionable])
    assert [atom.text for atom in result.atoms] == [
        constraint.content,
        *(m.content for m in questionable),
    ]
    assert [atom.kind for atom in result.atoms] == ["constraint", "request", "request", "request"]


def test_raw_gap_width_preserves_ordinals_and_hides_transient_metadata() -> None:
    """Moving raw requests through a tight budget retains where later turns originated."""
    raw = _user("Keep these values")
    spaced = ContextSpacedMessage(**raw.model_dump(), skipped_before=3, skipped_after=2)
    following = _user("One more request")
    result = project_context([spaced, following])
    assert [atom.message_index for atom in result.atoms] == [3, 6]
    assert source_width(spaced) == 6
    assert source_width(result.message()) == result.source_count == 7
    assert spaced.model_dump_json() == raw.model_dump_json()
    with pytest.raises(ValidationError, match="Inconsistent context projection carrier"):
        ContextProjectionMessage(role="tool", content="altered", projection=result)
