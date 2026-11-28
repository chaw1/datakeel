# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Scope tests for conservative required witnesses among ordinary conversational turns."""

import pytest

from datakeel.core.agent_models import ChatMessage, ToolCall
from datakeel.core.context_projection_models import ContextRetentionError
from datakeel.ontology.context_atoms import project_context, requires_retention, verify_retention
from datakeel.ontology.tool_models import ToolOutcome


def _user(text: str) -> ChatMessage:
    return ChatMessage(role="user", content=text)


@pytest.mark.parametrize(
    "text",
    [
        "Recipients see initials instead of full names.",
        "Encrypt all records",
        "Blur all faces",
        "Here are the results. Blur all faces.",
        "Here are the results. The cover sheet belongs with the signed packet.",
        "Check the fall delivery and prepare the outstanding invoice.",
        "El conjunto destinado al auditor merece un trato especial.",
        "只统计这个目录中的记录\uff0c哪些字段为空\uff1f",
        "Which files were counted? Please send the report to legal.",
    ],
)
def test_ongoing_or_uncertain_request_remains_after_an_answer(text: str) -> None:
    """A conversational acknowledgement cannot resolve an untyped continuing restriction."""
    messages = [_user(text), ChatMessage(role="assistant", content="Reviewed.")]
    assert requires_retention(messages, None)
    assert [atom.text for atom in project_context(messages, required_only=True).atoms] == [text]


@pytest.mark.parametrize(
    "text",
    [
        "Quarterly totals",
        "What were the totals?",
        "这份报告有多少条记录\uff1f",
        "已经收到了吗\uff1f",
    ],
)
def test_ordinary_topic_remains_verbatim_in_broad_projection(text: str) -> None:
    """An unanswered informational topic can use legacy budgeting without losing its original."""
    assert not requires_retention([_user(text)], None)
    assert project_context([_user(text)]).atoms[0].text == text


def test_report_needs_valid_reply_while_constraint_in_same_conversation_survives() -> None:
    """Match receipt IDs and success for the relevant turn without interpreting tool prose."""
    constraint = _user("Keep all review notes within this group.")
    report = _user("本次统计覆盖十家分店。")
    call = ChatMessage(role="assistant", tool_calls=[ToolCall(id="q", name="count_records")])
    outcome = ToolOutcome(name="count_records", status="SUCCEEDED")
    reply = ChatMessage(
        role="tool", name=outcome.name, tool_call_id="q", content=outcome.model_dump_json()
    )
    for incomplete in (
        [],
        [reply],
        [call, reply.model_copy(update={"tool_call_id": "different"})],
        [
            call,
            reply.model_copy(
                update={
                    "content": outcome.model_copy(update={"status": "FAILED"}).model_dump_json()
                }
            ),
        ],
    ):
        p = project_context([constraint, report], subsequent=incomplete, required_only=True)
        assert [a.text for a in p.atoms] == [constraint.content, report.content]
    complete = project_context([constraint, report], subsequent=[call, reply], required_only=True)
    assert [a.text for a in complete.atoms] == [constraint.content]


def test_minimum_verifier_rejects_reordered_or_duplicated_witnesses() -> None:
    """Independent hashes cannot legitimize repeated or reordered input occurrences."""
    original = [_user("Never include the account name."), _user("Never include the email.")]
    projection = project_context(original)
    for damaged in (projection.atoms[::-1], (*projection.atoms, projection.atoms[0])):
        packed = [projection.model_copy(update={"atoms": damaged}).message()]
        with pytest.raises(ContextRetentionError):
            verify_retention(original, packed, None, root_user=True, required_only=True)


def test_later_minimum_projection_remembers_which_report_was_answered() -> None:
    """Evict a completed report on a tighter second pass, preserving ambiguous obligations."""
    history = [
        _user("Include the cover letter with this packet."),
        _user("We measured 418 packets."),
        ChatMessage(role="assistant", content="Count recorded."),
    ]
    broad = project_context(history)
    assert len(broad.atoms) == 2
    assert broad.optional_ordinals == (1,)
    assert "optional_ordinals" not in broad.message().content
    minimum = project_context([broad.message()], required_only=True)
    assert minimum == project_context(history, required_only=True)
    assert [a.text for a in minimum.atoms] == [history[0].content]
