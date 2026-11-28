# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Extract working context only from direct speech and the current workspace snapshot."""

import json
import re
from collections.abc import Iterator, Sequence
from typing import Literal

from pydantic import Field, JsonValue, TypeAdapter, ValidationError

from datakeel.core.agent_models import ChatMessage
from datakeel.core.context_projection_models import (
    AtomKind,
    ContextAtom,
    ContextProjection,
    ContextProjectionMessage,
    ContextRetentionError,
    ContextSpacedMessage,
    source_width,
    text_hash,
)
from datakeel.core.models import AssetRef, BoundaryModel, JsonDocument
from datakeel.ontology.tool_models import ToolOutcome


class _Constraint(BoundaryModel):
    constraint_id: str = Field(min_length=1)
    constraint: str = Field(min_length=1)
    plan_id: str | None = Field(default=None, min_length=1)


class _Release(BoundaryModel):
    release_constraint: str = Field(min_length=1)


class _Request(BoundaryModel):
    request: str = Field(min_length=1)
    plan_id: str = Field(min_length=1)


type _Directive = _Constraint | _Release | _Request
_DIRECTIVE = TypeAdapter[_Directive](_Constraint | _Release | _Request)


class _Dataset(BoundaryModel):
    id: str = Field(min_length=1)
    name: str


class _Run(BoundaryModel):
    id: str = Field(min_length=1)
    status: Literal["QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "DENIED"]
    task_id: str | None = None
    has_receipt: bool


class _Plan(BoundaryModel):
    plan_id: str = Field(min_length=1)
    action_type: str
    status: Literal["PREPARED", "APPROVED", "REJECTED", "EXECUTED", "FAILED"]
    requires_approval: bool
    run: _Run | None = None


def _records[T: BoundaryModel](value: JsonValue, model: type[T]) -> Iterator[T]:
    if isinstance(value, list):
        for item in value:
            try:
                yield model.model_validate(item, strict=True)
            except ValidationError:
                continue


def _asset_id(ref: AssetRef) -> str:
    return json.dumps([ref.namespace, ref.asset_type, ref.asset_id], separators=(",", ":"))


def _fact(kind: AtomKind, source: str, text: str, revision: str = "") -> ContextAtom:
    digest = text_hash(text)
    return ContextAtom(
        authority="workspace",
        kind=kind,
        source_id=source,
        source_revision=revision or digest,
        text=text,
        span_end=len(text),
        span_hash=digest,
    )


def _sources(facts: JsonDocument) -> Iterator[ContextAtom]:
    # Only freshly supplied versioned bindings can assert an asset version. A
    # workspace dataset row describes its current metadata, never its manifest.
    bound = facts.root.get("dataset_id")
    seen_bound = False
    for ref in _records(facts.root.get("asset_refs"), AssetRef):
        if ref.version and ref.asset_id:
            yield _fact(
                "source", _asset_id(ref), ref.model_dump_json(exclude_none=True), ref.version
            )
            if ref.asset_type == "dataset" and ref.namespace == "default" and ref.asset_id == bound:
                seen_bound = True
    if not seen_bound:
        for row in _records(facts.root.get("datasets"), _Dataset):
            if row.id == bound:
                yield _fact("source", _asset_id(AssetRef(asset_id=row.id)), row.model_dump_json())


def _workspace(facts: JsonDocument | None) -> tuple[list[ContextAtom], set[str]]:
    if facts is None:
        return [], set()
    atoms = list(_sources(facts))
    completed: set[str] = set()
    for plan in _records(facts.root.get("plans"), _Plan):
        atoms.append(_fact("action", plan.plan_id, plan.model_dump_json(exclude_none=True)))
        if plan.run:
            if plan.run.task_id:
                atoms.append(_fact("task", plan.run.task_id, plan.run.model_dump_json()))
            if plan.run.status == "SUCCEEDED" and plan.run.has_receipt:
                completed.add(plan.plan_id)
    unique = {atom.atom_id: atom for atom in atoms}
    return sorted(
        unique.values(), key=lambda a: (a.kind, a.source_id, a.source_revision, a.text)
    ), completed


def _unique_fields(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        msg = "Ambiguous directive"
        raise ValueError(msg)
    return fields


def _directive(message: ChatMessage) -> _Directive | None:
    if message.role == "user" and message.name is None and message.content.lstrip().startswith("{"):
        try:
            value = json.loads(message.content, object_pairs_hook=_unique_fields)
            return _DIRECTIVE.validate_python(value, strict=True)
        except (ValueError, RecursionError):
            pass
    return None


def _speech(message: ChatMessage, index: int, *, root_user: bool) -> ContextAtom | _Release:
    directive = _directive(message) if root_user else None
    if isinstance(directive, _Release):
        return directive
    digest = text_hash(message.content)
    return ContextAtom(
        authority="user" if root_user else "delegated",
        kind="constraint" if isinstance(directive, _Constraint) else "request",
        source_id=f"message/{index}",
        source_revision=digest,
        message_index=index,
        text=message.content,
        span_end=len(message.content),
        span_hash=digest,
        constraint_id=directive.constraint_id if isinstance(directive, _Constraint) else None,
        plan_id=directive.plan_id if directive else None,
    )


def _speech_history(
    messages: Sequence[ChatMessage], offset: int, *, root_user: bool
) -> tuple[list[ContextAtom], int]:
    atoms: list[ContextAtom] = []
    cursor = offset
    authority = "user" if root_user else "delegated"
    for message in messages:
        if isinstance(message, ContextProjectionMessage):
            atoms.extend(atom for atom in message.projection.atoms if atom.authority == authority)
            cursor += message.projection.source_count
            continue
        if message.role == "user" and message.name is None and message.content:
            index = cursor + (
                message.skipped_before if isinstance(message, ContextSpacedMessage) else 0
            )
            value = _speech(message, index, root_user=root_user)
            if isinstance(value, _Release):
                atoms = [atom for atom in atoms if atom.constraint_id != value.release_constraint]
            else:
                atoms.append(value)
        cursor += source_width(message)
    return atoms, cursor - offset


# A completion can close an ordinary turn. It never closes an explicit binding,
# a prohibition, or a declared ongoing scope, even if the next read succeeded.
_CONTINUING = re.compile(
    r"\b(?:never|always|only|must|shall|should|cannot|can.t|don.t|not|no|avoid|without|"
    r"unless|until|whenever|throughout|across|ongoing|future|remain|retain|keep|"
    r"private|privacy|confidential|secret|restricted|restriction|constraint|"
    r"redact(?:ed)?|anonymi[sz]e|policy|forbid(?:den)?|prohibit(?:ed)?|"
    r"require(?:d|ment)?|exclude|limit|except|strictly|permitted|preserve|"
    r"within|instead|rather|expect|ensure|protect|withhold|allowed|audience|stay(?:s)?|"
    r"every|each|sole|solely|permanent|mask(?:ed)?)\b|"
    r"禁止|不得|不能|不要|勿|仅|只(?:能|许|允许|统计)|必须|始终|保密|隐私|保留|约束|限制|脱敏",
    re.IGNORECASE,
)
_INQUIRY = re.compile(
    r"(?:who|when|where|how|which|what|why|is|are|did|does|have|has)\b[^.?!\n]*\??|"
    r"[^。?!\uff1f\n]*(?:多少|哪些|哪个|什么|谁|如何|为什么|何时|几个|吗|呢)"
    r"[^。?!\uff1f\n]*[?\uff1f]?",
    re.IGNORECASE,
)
_CATALOG_QUERY = re.compile(
    r"(?:please\s+)?(?:list|show|inspect|display|enumerate)\s+"
    r"(?:(?:all|the|available|current|my)\s+)*(?:data(?:sets)?|data sets|catalog)[.!?]?",
    re.IGNORECASE,
)
_REQUEST_START = re.compile(
    r"^(?:please|can you|could you|would you|i need|i want|stop|wait|continue|"
    r"review|verify|check|read|inspect|send|publish|remove|delete|upload|export|"
    r"create|build|find|compare|use|make|attach|record|track|audit|redact|"
    r"encrypt|blur|hash|sign|hide|pseudonymi[sz]e)\b|^请(?!问)",
    re.IGNORECASE,
)
_REPORT = re.compile(
    r"^(?:here (?:is|are)|there (?:is|are|was|were)|(?:i|we) (?:found|observed|"
    r"counted|measured|reviewed)|以下(?:是|为)|这是|本次统计|统计结果)|"
    r"^.{1,100} (?:contained|totaled|increased|decreased|reached|accounted for)\b|"
    r"^[^.!?。\uff01\uff1f\uff1a:\n]{1,80}[:\uff1a]",
    re.IGNORECASE,
)
_CAPTION = re.compile(
    r"[\w-]+|follow[- ]up|"
    r"(?:recent|latest|previous|earlier|prior|older|current|next|first|last|new|"
    r"daily|weekly|monthly|quarterly|annual|yearly|seasonal|historical|financial)"
    r"(?:[ \t]+[\w-]+)+",
    re.IGNORECASE,
)


type _SpeechAct = Literal["required", "report", "topic"]
_SENTENCES = re.compile(r"[.!?。\uff01\uff1f;\uff1b\n]+|,\s*(?:and|then)\s+", re.IGNORECASE)


def _clause_act(text: str) -> _SpeechAct:
    if _INQUIRY.fullmatch(text) or _CATALOG_QUERY.fullmatch(text):
        return "topic"
    if _REQUEST_START.search(text):
        return "required"
    if _REPORT.search(text) and not _REQUEST_START.search(text.partition(":")[2].lstrip()):
        return "report"
    if text.isascii() and _CAPTION.fullmatch(text):
        return "topic"
    return "required"


def _speech_act(text: str) -> _SpeechAct:
    text = text.strip()
    if not text or text.startswith(("{", "[")) or _CONTINUING.search(text):
        return "required"
    # A report or question can also contain a separate obligation in the same user message.
    acts = {_clause_act(part.strip()) for part in _SENTENCES.split(text) if part.strip()}
    if not acts or "required" in acts:
        return "required"
    return "report" if "report" in acts else "topic"


def _completed_read(message: ChatMessage, calls: dict[str, str]) -> bool:
    if not message.tool_call_id or calls.get(message.tool_call_id) != message.name:
        return False
    try:
        outcome = ToolOutcome.model_validate_json(message.content)
    except ValidationError:
        return False
    if outcome.name != message.name or outcome.status != "SUCCEEDED":
        return False
    del calls[message.tool_call_id]
    return not calls


def _ordinary_indices(messages: Sequence[ChatMessage], offset: int) -> set[int]:
    """Recognize ordinary speech acts and receipts without interpreting evidence prose."""
    ordinary: set[int] = set()
    cursor = offset
    pending: int | None = None
    calls: dict[str, str] = {}
    for message in messages:
        index = cursor + (
            message.skipped_before if isinstance(message, ContextSpacedMessage) else 0
        )
        cursor += source_width(message)
        if isinstance(message, ContextProjectionMessage):
            ordinary.update(message.projection.optional_ordinals)
            pending = None
            calls = {}
        elif message.role == "user" and message.name is None:
            act = _speech_act(message.content)
            pending = index if act == "report" else None
            if act == "topic":
                ordinary.add(index)
            calls = {}
        elif pending is not None and message.role == "assistant":
            calls = {call.id: call.name for call in message.tool_calls}
            if message.content.strip() and not calls:
                ordinary.add(pending)
        elif pending is not None and message.role == "tool" and _completed_read(message, calls):
            ordinary.add(pending)
    return ordinary


def requires_retention(
    messages: Sequence[ChatMessage], facts: JsonDocument | None, *, root_user: bool = True
) -> bool:
    """Indicate whether any source-bound fact or unresolved required speech needs a hard cap."""
    return bool(project_context(messages, facts, root_user=root_user, required_only=True).atoms)


def project_context(
    messages: Sequence[ChatMessage],
    facts: JsonDocument | None = None,
    *,
    offset: int = 0,
    root_user: bool = True,
    subsequent: Sequence[ChatMessage] = (),
    required_only: bool = False,
) -> ContextProjection:
    """Project an omitted slice, resolving lifetimes against fresh facts and retained tail.

    Tool output, model speech, memory, visual blocks and serialized summaries are
    never sources of policy. A receipt closes only an explicitly bound plan scope.
    An exact release directive closes prior occurrences of its constraint ID.
    A broad feasible projection keeps ordinary dialogue verbatim. A minimum projection
    omits completed ordinary turns while preserving unresolved and continuing speech.
    """
    recorded, count = _speech_history(messages, offset, root_user=root_user)
    workspace, closed_plans = _workspace(facts)
    releases = {
        directive.release_constraint
        for message in subsequent
        if root_user and isinstance(directive := _directive(message), _Release)
    }
    ordinary = _ordinary_indices((*messages, *subsequent), offset)
    active = [
        atom
        for atom in recorded
        if atom.constraint_id not in releases
        and atom.plan_id not in closed_plans
        and (not required_only or atom.message_index not in ordinary)
    ]
    optional = tuple(
        a.message_index
        for a in active
        if a.message_index is not None and a.message_index in ordinary
    )
    return ContextProjection(
        source_count=count, atoms=(*active, *workspace), optional_ordinals=optional
    )


def verify_retention(
    originals: Sequence[ChatMessage],
    packed: Sequence[ChatMessage],
    facts: JsonDocument | None,
    *,
    root_user: bool,
    required_only: bool = False,
) -> None:
    """Check the actual packed witnesses against the uncompressed sources before dispatch."""
    original = project_context(originals, facts, root_user=root_user)
    expected = (
        project_context(originals, facts, root_user=root_user, required_only=True)
        if required_only
        else original
    )
    actual = project_context(packed, facts, root_user=root_user)
    identifiers = {atom.atom_id for atom in actual.atoms}
    ordered = tuple(atom for atom in original.atoms if atom.atom_id in identifiers)
    if actual.atoms != ordered or any(atom.atom_id not in identifiers for atom in expected.atoms):
        msg = "Packed context does not preserve required source spans and origins"
        raise ContextRetentionError(msg)
    workspace = tuple(a for a in expected.atoms if a.authority == "workspace")
    for message in packed:
        if isinstance(message, ContextProjectionMessage):
            carried = message.projection
            sources = tuple(a for a in carried.atoms if a.authority == "workspace")
            if (
                sources != workspace
                or not set(carried.optional_ordinals) <= set(original.optional_ordinals)
                or message.content != carried.model_dump_json(exclude_none=True)
            ):
                msg = "Rendered context does not match current source witnesses"
                raise ContextRetentionError(msg)
