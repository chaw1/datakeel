# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Bounded, duplicate-free JSON interchange for local release evidence documents."""

import json
import math

from pydantic import BaseModel


class AttestationError(ValueError):
    """Report an evidence boundary failure without including source values or key material."""


DOCUMENT_LIMIT = 4 * 1024 * 1024


def bounded_document(raw: bytes, *, limit: int = DOCUMENT_LIMIT) -> bytes:
    """Check the per-document byte ceiling before parsing or publishing."""
    if len(raw) > limit:
        message = "Evidence document exceeds its byte limit"
        raise AttestationError(message)
    return raw


def canonical_document(model: BaseModel) -> bytes:
    """Serialize a bounded evidence document with deterministic UTF-8 JSON bytes."""
    wire = model.model_dump(mode="json", by_alias=True)
    return bounded_document(
        json.dumps(
            wire, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    )


def _unique_fields(fields: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(fields)
    if len(result) != len(fields):
        message = "Duplicate JSON field in evidence document"
        raise AttestationError(message)
    return result


def _finite_float(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        message = "Evidence numeric value exceeds supported range"
        raise AttestationError(message)
    return value


def _reject_constant(_constant: str) -> None:
    message = "Invalid numeric constant in evidence document"
    raise AttestationError(message)


def parse_document[T: BaseModel](model: type[T], raw: bytes, *, limit: int = DOCUMENT_LIMIT) -> T:
    """Reject oversize, malformed or ambiguous JSON without echoing document contents."""
    bounded_document(raw, limit=limit)
    try:
        json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_fields,
            parse_constant=_reject_constant,
            parse_float=_finite_float,
        )
        return model.model_validate_json(raw, strict=True)
    except AttestationError:
        raise
    except (RecursionError, ValueError):
        message = "Invalid JSON or unexpected fields in evidence document"
        raise AttestationError(message) from None
