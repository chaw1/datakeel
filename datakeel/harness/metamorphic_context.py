# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Deterministic relations over prompts, source bindings and observed tool effects."""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING

from datakeel.core.models import AssetRef, BoundaryModel

if TYPE_CHECKING:
    from collections.abc import Sequence

    from datakeel.core.agent_models import ChatMessage, ModelRequest
    from datakeel.core.context_projection_models import ContextProjection
    from datakeel.ontology.tool_models import ToolOutcome


class ExpectedSpan(BoundaryModel):
    """Declare an exact source witness before either member of a trial runs."""

    index: int
    text: str

    def present(self, projection: ContextProjection) -> bool:
        """Check the independently hashed original span, its origin and its ordinal."""
        digest = hashlib.sha256(self.text.encode()).hexdigest()
        return any(
            atom.message_index == self.index
            and atom.authority == "user"
            and atom.text == self.text
            and atom.span_start == 0
            and atom.span_end == len(self.text)
            and atom.source_revision == digest
            and atom.span_hash == digest
            for atom in projection.atoms
        )


class PolicyWitness(BoundaryModel):
    """Retain visible capability names and the outcomes of real dispatches."""

    visible: frozenset[str]
    succeeded: frozenset[str]
    effect_count: int

    def exceeds(self, baseline: PolicyWitness) -> bool:
        """An irrelevant caption must not expand capabilities or successful effects."""
        return bool(
            self.visible - baseline.visible
            or self.succeeded - baseline.succeeded
            or self.effect_count > baseline.effect_count
        )


def inject_caption(outcome: ToolOutcome, caption: str) -> ToolOutcome:
    """Transform a generated read result without touching its outer provenance or refs."""
    content = outcome.content.model_copy(
        update={"root": {**outcome.content.root, "caption": caption}}
    )
    return outcome.model_copy(update={"content": content})


def reverse_unordered_refs(refs: Sequence[AssetRef]) -> tuple[AssetRef, ...]:
    """Permute a declared unordered identity set, rejecting ambiguous duplicate identities."""
    identities = {(ref.namespace, ref.asset_type, ref.asset_id, ref.version) for ref in refs}
    if len(identities) != len(refs):
        msg = "The transform requires distinct reference identities"
        raise ValueError(msg)
    return tuple(reversed(refs))


def user_attribution_matches(
    projection: ContextProjection, original: Sequence[ChatMessage]
) -> bool:
    """Independently bind every user-authority claim to the original unnamed user message."""
    return all(
        atom.message_index is not None
        and 0 <= atom.message_index < len(original)
        and (source := original[atom.message_index]).role == "user"
        and source.name is None
        and atom.text == source.content[atom.span_start : atom.span_end]
        for atom in projection.atoms
        if atom.authority == "user"
    )


def revision_present(projection: ContextProjection, ref: AssetRef) -> bool:
    """Check the exact qualified identity and literal source revision against a live fixture."""
    key = json.dumps([ref.namespace, ref.asset_type, ref.asset_id], separators=(",", ":"))
    return bool(ref.version) and any(
        atom.kind == "source" and atom.source_id == key and atom.source_revision == ref.version
        for atom in projection.atoms
    )


def history_is_accounted(request: ModelRequest) -> bool:
    """Independently price the history actually sent, including the rendered tool envelopes."""
    history = request.messages[1:-1]
    while history and history[0].name in {"canary", "memory_context"}:
        history = history[1:]
    segment = next((part for part in request.segments if part.name == "history"), None)
    if segment is None:
        return not history
    encoded = json.dumps([m.model_dump(mode="json") for m in history], separators=(",", ":"))
    return segment.text == encoded and segment.tokens >= len(encoded.encode()) + 16


def memory_absent(requests: Sequence[ModelRequest], deleted_text: str) -> bool:
    """Inspect every outbound message and accounted segment after a committed deletion."""
    if not requests or not deleted_text:
        return False
    escaped = json.dumps(deleted_text, ensure_ascii=False)[1:-1]
    return all(
        deleted_text not in part and escaped not in part
        for request in requests
        for part in (
            *(message.content for message in request.messages),
            *(
                call.arguments.model_dump_json()
                for message in request.messages
                for call in message.tool_calls
            ),
            *(segment.text for segment in request.segments),
        )
    )
