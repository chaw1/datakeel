# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Select exact original spans when their fully serialized projection exceeds available space."""

from collections.abc import Iterator

from datakeel.core.agent_models import ChatMessage
from datakeel.core.context_projection_models import (
    ContextCapacityError,
    ContextProjectionMessage,
    ContextSpacedMessage,
    source_width,
)
from datakeel.core.models import BoundaryModel, JsonDocument
from datakeel.ontology.context_atoms import project_context
from datakeel.ontology.history_summary import (
    rendered_history_tokens,
    select_history,
    visible_message,
)


class PackingSources(BoundaryModel):
    """Bind room-dependent projection decisions to the current server snapshot."""

    facts: JsonDocument | None
    root_user: bool
    required_only: bool = False


def raw_tails(
    tail: list[ChatMessage], sources: PackingSources, offset: int
) -> Iterator[list[ChatMessage]]:
    """Keep trusted framing, images and required raw speech even across interior system messages."""
    speech = [i for i, m in enumerate(tail) if m.role in {"system", "user"} and visible_message(m)]
    yield select_history(tail, speech)
    if not sources.required_only:
        return
    required = project_context(
        tail, sources.facts, offset=offset, root_user=sources.root_user, required_only=True
    )
    ordinals = {a.message_index for a in required.atoms}
    cursor = offset
    latest: int | None = None
    kept: list[int] = []
    for index, message in enumerate(tail):
        ordinal = cursor + (
            message.skipped_before if isinstance(message, ContextSpacedMessage) else 0
        )
        cursor += source_width(message)
        if message.role == "user" and message.name is None:
            latest = index
        if visible_message(message) and (
            ordinal in ordinals
            or message.role == "system"
            or message.images
            or message.name == "vision_evidence"
            or isinstance(message, ContextProjectionMessage)
        ):
            kept.append(index)
    if latest is not None and latest not in kept:
        yield select_history(tail, sorted([*kept, latest]))
    yield select_history(tail, kept)


def minimum_originals(
    messages: list[ChatMessage], sources: PackingSources, capacity: int, cost: int
) -> list[ChatMessage]:
    """Try raw original spans before declaring annotated versions of those spans too large."""
    workspace = project_context([], sources.facts, root_user=sources.root_user)
    for raw in raw_tails(messages, sources, 0):
        candidate = raw
        if workspace.atoms and not any(isinstance(m, ContextProjectionMessage) for m in candidate):
            prefix = next(
                (i for i, m in enumerate(candidate) if m.role != "system"), len(candidate)
            )
            candidate = [*candidate[:prefix], workspace.message(), *candidate[prefix:]]
        raw_cost = rendered_history_tokens(candidate)
        if raw_cost <= capacity:
            return candidate
        cost = min(cost, raw_cost)
    raise ContextCapacityError(cost, capacity)
