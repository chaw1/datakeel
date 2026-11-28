# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Synchronously export sanitized execution trees over checked OTLP/HTTP."""

from __future__ import annotations

import math
import os
from typing import TYPE_CHECKING

from sqlalchemy.exc import SQLAlchemyError

from datakeel.core.errors import ExecutionError, ValidationError
from datakeel.harness.otel_checked import CheckedOTLPSpanExporter, CheckedSpanProcessor
from datakeel.harness.otel_spans import to_readable
from datakeel.harness.trace_tree import execution_spans
from datakeel.harness.trace_tree_facts import load_groups

if TYPE_CHECKING:
    from datakeel.storage.database import Database


def _validate_protocol() -> None:
    # The official SDK owns these unprefixed variables at its adapter boundary.
    for name in ("OTEL_EXPORTER_OTLP_PROTOCOL", "OTEL_EXPORTER_OTLP_TRACES_PROTOCOL"):
        value = os.environ.get(name)
        if value is not None and value.strip().lower() != "http/protobuf":
            msg = f"{name} must be http/protobuf"
            raise ValidationError(msg)


def export_traces(db: Database, conversation_id: str | None = None) -> int:
    """Return the collector-accepted span count, failing if any delivery fails."""
    _validate_protocol()
    try:
        groups = load_groups(db, conversation_id)
    except SQLAlchemyError as error:
        msg = "Trace database is missing its required schema; run datakeel migrate first"
        raise ExecutionError(msg) from error
    if not groups:
        return 0
    if not all(math.isfinite(float(call.cost_usd)) for group in groups for call in group.models):
        msg = "Trace cost must be finite before OTLP export"
        raise ValidationError(msg)

    processor = CheckedSpanProcessor(CheckedOTLPSpanExporter())
    try:
        for group in groups:
            for span in execution_spans(group):
                processor.on_end(to_readable(span))
        if not processor.force_flush():
            msg = "OTLP export failed; not all spans were accepted"
            raise ExecutionError(msg)
    finally:
        processor.shutdown()
    if processor.failed:
        msg = "OTLP export failed during flush or shutdown"
        raise ExecutionError(msg)
    return processor.accepted
