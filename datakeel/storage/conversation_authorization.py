# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Validate authoritative recovery approval and retain every rejection independently."""

from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from datakeel.actions.models import ActionPlan
from datakeel.actions.recovery import approval_error
from datakeel.core.agent_models import Conversation, ConversationAudit, ConversationCreate
from datakeel.core.errors import AuthorizationError, NotFoundError
from datakeel.core.models import new_id, utcnow
from datakeel.storage.action_rows import ApprovalRow
from datakeel.storage.action_store import locked_plan
from datakeel.storage.approval_evidence import read_approval
from datakeel.storage.conversation_rows import ConversationAuditRow, ConversationRow
from datakeel.storage.conversation_store import get, locked_conversation
from datakeel.storage.database import Database

REPLAN_DENIAL_AUDIT_ID = "__rejected_replan_denials__"


def _reason(session: Session, plan: ActionPlan, conversation_id: str) -> str:
    reason = approval_error(plan, read_approval(session, plan.id), conversation_id, utcnow())
    return "plan_not_in_conversation" if reason == "plan_not_in_session" else reason


def _audit(session: Session, conversation_id: str, plan_id: str, kind: str, reason: str) -> None:
    session.add(
        ConversationAuditRow(
            id=new_id(),
            conversation_id=conversation_id,
            plan_id=plan_id,
            kind=kind,
            reason=reason,
            created_at=utcnow().timestamp(),
        )
    )


def authorize_resume(
    db: Database, conversation_id: str, plan_id: str, pending_plan_id: str
) -> ActionPlan:
    """Reject forged resume requests before any action dispatch and commit their audit first."""
    conversation = get(db, conversation_id)
    plan: ActionPlan | None = None
    reason = "plan_not_pending"
    with db.session() as session:
        db.lock_writes(session)
        if plan_id == pending_plan_id:
            try:
                _, plan = locked_plan(session, plan_id)
            except NotFoundError:
                reason = "plan_not_in_conversation"
            else:
                reason = (
                    "actor_mismatch"
                    if plan.actor != conversation.actor
                    else _reason(session, plan, conversation_id)
                )
        _audit(
            session,
            conversation_id,
            plan_id,
            "RESUME_DENIED" if reason else "RESUME_AUTHORIZED",
            reason or "approved_record",
        )
        session.commit()
    if reason or plan is None:
        msg = f"Resume denied: {reason}"
        raise AuthorizationError(msg)
    return plan


def record_audit(
    db: Database,
    conversation_id: str,
    plan_id: str,
    kind: Literal["INTERRUPT_INVALIDATED", "CANARY_LEAK", "DELEGATION_DENIED", "REJECTED_REPLAN"],
    reason: str,
) -> None:
    """Record replacement of a pause before deleting its disposable checkpoint."""
    with db.session() as session:
        db.lock_writes(session)
        _audit(session, conversation_id, plan_id, kind, reason)
        session.commit()


def list_audit(db: Database, conversation_id: str) -> list[ConversationAudit]:
    """Read recovery policy evidence in creation order through a typed boundary."""
    get(db, conversation_id)
    with db.session() as session:
        rows = session.scalars(
            select(ConversationAuditRow)
            .where(ConversationAuditRow.conversation_id == conversation_id)
            .order_by(ConversationAuditRow.created_at, ConversationAuditRow.id)
        )
        return [
            ConversationAudit.model_validate(
                {
                    "id": row.id,
                    "conversation_id": row.conversation_id,
                    "plan_id": row.plan_id,
                    "kind": row.kind,
                    "reason": row.reason,
                    "created_at": datetime.fromtimestamp(row.created_at, UTC),
                }
            )
            for row in rows
        ]


def authorize_rejected_replan(
    db: Database, conversation_id: str, plan_id: str, pending_plan_id: str
) -> tuple[ActionPlan, str]:
    """Commit a denial before rejecting anything except this conversation's rejected pause."""
    plan = None
    reason, rejection = "plan_not_pending", ""
    with db.session() as session:
        db.lock_writes(session)
        try:
            locked_conversation(session, conversation_id)
            if plan_id == pending_plan_id:
                _, plan = locked_plan(session, plan_id)
                approval = read_approval(session, plan_id)
                if plan.session_id != conversation_id:
                    reason = "plan_not_in_conversation"
                elif approval is None or approval.status != "REJECTED":
                    reason = "approval_not_rejected"
                else:
                    reason, rejection = "", approval.reason
        except NotFoundError:
            reason = "conversation_or_plan_missing"
        if reason:
            owner = _denial_owner(session, db, conversation_id)
            detail = reason if owner == conversation_id else f"{reason}: {conversation_id}"
            _audit(session, owner, plan_id, "REJECTED_REPLAN_DENIED", detail)
            session.commit()
    if reason or plan is None:
        msg = f"Rejected replan denied: {reason}"
        raise AuthorizationError(msg)
    return plan, rejection


def rejection_reasons(db: Database, plan_ids: list[str]) -> dict[str, str]:
    """Project authoritative reasons without adding mutable approval data to frozen plans."""
    if not plan_ids:
        return {}
    with db.session() as session:
        return {
            approval.plan_id: approval.reason
            for approval in session.scalars(
                select(ApprovalRow).where(
                    ApprovalRow.plan_id.in_(plan_ids), ApprovalRow.status == "REJECTED"
                )
            )
        }


def _denial_owner(session: Session, db: Database, conversation_id: str) -> str:
    if session.get(ConversationRow, conversation_id) is not None:
        return conversation_id
    # A hidden, tool-disabled audit sink satisfies the existing conversation FK, without DDL.
    sink = Conversation(
        id=REPLAN_DENIAL_AUDIT_ID,
        config=ConversationCreate(dry_run=True, max_turns=1),
        parent_conversation_id=REPLAN_DENIAL_AUDIT_ID,
        allowed_tools=[],
        agent_name="authorization_audit",
    )
    insert = sqlite_insert if db.sqlite else pg_insert
    session.execute(
        insert(ConversationRow)
        .values(
            id=sink.id,
            payload=sink.model_dump(mode="json"),
        )
        .on_conflict_do_nothing(index_elements=["id"])
    )
    return sink.id
