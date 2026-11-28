# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Encode persisted execution facts with stable trace contexts and explicit timestamps."""

import hashlib
import json
from datetime import UTC, datetime
from typing import Literal

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import Event, ReadableSpan
from opentelemetry.sdk.util.instrumentation import InstrumentationScope
from opentelemetry.trace import Link, SpanContext, SpanKind, Status, StatusCode, TraceFlags
from pydantic import Field

from datakeel import __version__
from datakeel.core.models import BoundaryModel

type AttributeValue = str | int | float | bool | tuple[str, ...]
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_RESOURCE = Resource({"service.name": "datakeel", "service.version": __version__})
_SCOPE = InstrumentationScope("datakeel.harness.otel", __version__)


def safe_id(value: str) -> str:
    """Fingerprint all source IDs, including UUID-shaped credentials and external IDs."""
    return "sha256:" + hashlib.sha256(value.encode()).hexdigest()


def unix_ns(value: datetime) -> int:
    """Convert a stored UTC timestamp without floating-point precision loss."""
    utc_value = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    delta = utc_value - _EPOCH
    return ((delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds) * 1000


def _otel_id(size: int, *parts: str) -> int:
    # An encoded tuple keeps opaque values such as "a:b" in their own domain.
    identity = json.dumps(("datakeel.otlp.v1", *parts), separators=(",", ":")).encode()
    return int.from_bytes(hashlib.sha256(identity).digest()[:size]) or 1


class SpanRef(BoundaryModel):
    """Identify one logical span within its durable accounting group."""

    group: str
    kind: Literal["root", "agent", "tool", "model"]
    id: str

    def context(self) -> SpanContext:
        """Reproduce identical OTLP identifiers without collector or process state."""
        return SpanContext(
            trace_id=_otel_id(16, "trace", self.group),
            span_id=_otel_id(8, self.kind, self.group, self.id),
            is_remote=False,
            trace_flags=TraceFlags(TraceFlags.SAMPLED),
        )


class SpanEvent(BoundaryModel):
    """Carry a projected event at the recorded instant."""

    name: str
    timestamp: int
    attributes: dict[str, AttributeValue] = Field(default_factory=dict)


class TraceSpan(BoundaryModel):
    """Carry a closed fact or an explicitly labelled activity envelope to the SDK."""

    ref: SpanRef
    name: str
    start: int
    end: int
    parent: SpanRef | None = None
    links: tuple[SpanRef, ...] = ()
    events: tuple[SpanEvent, ...] = ()
    attributes: dict[str, AttributeValue] = Field(default_factory=dict)
    error: str | None = None


def to_readable(span: TraceSpan) -> ReadableSpan:
    """Encode the projection without consulting process samplers, clocks or resource tags."""
    return ReadableSpan(
        name=span.name,
        context=span.ref.context(),
        parent=span.parent.context() if span.parent else None,
        kind=SpanKind.CLIENT if span.ref.kind == "model" else SpanKind.INTERNAL,
        start_time=span.start,
        end_time=span.end,
        attributes=span.attributes,
        events=tuple(Event(e.name, e.attributes, timestamp=e.timestamp) for e in span.events),
        links=tuple(Link(ref.context()) for ref in span.links),
        status=Status(StatusCode.ERROR, span.error) if span.error else Status(StatusCode.UNSET),
        resource=_RESOURCE,
        instrumentation_scope=_SCOPE,
    )
