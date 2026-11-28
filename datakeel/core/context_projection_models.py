# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Immutable witnesses for required prompt data derived from one conversation."""

from hashlib import sha256
from typing import Literal, Self

from pydantic import Field, model_validator

from datakeel.core.agent_models import ChatMessage
from datakeel.core.errors import BudgetError, DatakeelError
from datakeel.core.models import BoundaryModel

type AtomKind = Literal["constraint", "request", "action", "task", "source"]
type Origin = Literal["user", "delegated", "workspace"]


def text_hash(text: str) -> str:
    """Hash the original UTF-8 bytes, without normalization or trimming."""
    return sha256(text.encode("utf-8")).hexdigest()


class ContextAtom(BoundaryModel):
    """Preserve a whole original message or canonical server field as one exact span.

    All spans begin at zero and end at len(text) in the indicated source. A message
    ordinal identifies separate occurrences of equal text. The workspace publishes
    data witnesses only and cannot create a user constraint.
    """

    kind: AtomKind
    authority: Origin
    source_id: str = Field(min_length=1)
    source_revision: str = Field(min_length=1)
    message_index: int | None = Field(default=None, ge=0)
    text: str
    span_start: Literal[0] = 0
    span_end: int = Field(ge=0)
    span_hash: str
    constraint_id: str | None = None
    plan_id: str | None = None

    @model_validator(mode="after")
    def verify_span(self) -> Self:
        """Verify the span and restrict writable policy metadata to direct user speech."""
        if self.span_end != len(self.text) or self.span_hash != text_hash(self.text):
            msg = "Context span hash mismatch"
            raise ValueError(msg)
        if self.authority == "workspace":
            valid = self.kind in {"action", "source", "task"} and self.message_index is None
        else:
            valid = (
                self.message_index is not None
                and self.source_id == f"message/{self.message_index}"
                and self.source_revision == self.span_hash
                and (
                    self.kind == "request"
                    or (self.kind == "constraint" and self.authority == "user")
                )
            )
        if not valid or (self.constraint_id is not None and self.kind != "constraint"):
            msg = "Inconsistent context origin"
            raise ValueError(msg)
        return self

    @property
    def atom_id(self) -> str:
        """Bind identity to the complete typed witness, including origin, scope and span."""
        return text_hash(self.model_dump_json(exclude_none=True))


class ContextProjection(BoundaryModel):
    """Accounted prompt projection and its represented width in the original transcript."""

    source_count: int = Field(ge=0)
    atoms: tuple[ContextAtom, ...]
    # Preserve local completion evidence when an ordinary reply leaves the rendered history.
    optional_ordinals: tuple[int, ...] = Field(default=(), exclude=True, repr=False)

    @property
    def digest(self) -> str:
        """Identify ordered atom witnesses independently of how many observations were folded."""
        return text_hash("".join(atom.atom_id for atom in self.atoms))

    def message(self) -> "ContextProjectionMessage":
        """Render a transient message that preserves its trusted local provenance."""
        return ContextProjectionMessage(
            role="user",
            name="context_projection",
            content=self.model_dump_json(exclude_none=True),
            projection=self,
        )


class ContextProjectionMessage(ChatMessage):
    """Carry typed provenance only in memory; wire bytes cannot restore this subtype."""

    projection: ContextProjection = Field(exclude=True, repr=False)

    @model_validator(mode="after")
    def verify_rendering(self) -> Self:
        """Require the prompt wire content to match the typed in-memory projection."""
        if (
            self.role != "user"
            or self.name != "context_projection"
            or self.content != self.projection.model_dump_json(exclude_none=True)
            or self.images
            or self.tool_calls
            or self.tool_call_id is not None
        ):
            msg = "Inconsistent context projection carrier"
            raise ValueError(msg)
        return self


class ContextSpacedMessage(ChatMessage):
    """A raw retained message with gaps in the original transcript on either side."""

    skipped_before: int = Field(default=0, exclude=True, ge=0)
    skipped_after: int = Field(default=0, exclude=True, ge=0)


def source_width(message: ChatMessage) -> int:
    """Return the number of original transcript positions represented by this message."""
    if isinstance(message, ContextProjectionMessage):
        return message.projection.source_count
    if isinstance(message, ContextSpacedMessage):
        return message.skipped_before + 1 + message.skipped_after
    return 1


class ContextRetentionError(DatakeelError):
    """A packed prompt failed an internal provenance or required-span integrity check."""


class ContextCapacityError(BudgetError):
    """Required prompt context cannot fit the available reservation before a model call."""

    def __init__(self, required_tokens: int, available_tokens: int) -> None:
        """Expose counts without disclosing any prompt content."""
        self.required_tokens = required_tokens
        self.available_tokens = available_tokens
        super().__init__(
            f"Context capacity exceeded: required {required_tokens} input tokens, "
            f"available {available_tokens}. Shorten the request or increase the context budget."
        )
