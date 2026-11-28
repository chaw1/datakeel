# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Parse layout-v1 JSON and map NFC text intervals back to original page geometry."""

from __future__ import annotations

import hashlib
import json
import math
from bisect import bisect_left, bisect_right
from typing import TYPE_CHECKING

from datakeel.core.document_interchange_models import (
    ADAPTER_SHA256,
    HeadingBlock,
    LayoutDocument,
    NormalizedDocumentProjection,
    ProjectedBlock,
    TableBlock,
    TextSpan,
    normalize_layout_text,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from typing import Never

    from datakeel.core.document_interchange_models import LayoutBlock

MAX_INPUT_BYTES = 2 * 1024 * 1024
MAX_JSON_DEPTH = 8
MAX_JSON_ITEMS = 65_536
_BLOCK_SEPARATOR = "\n\n"


def _structural_characters(document: str) -> Iterator[str]:
    quoted = escaped = False
    for char in document:
        if escaped:
            escaped = False
        elif quoted and char == "\\":
            escaped = True
        elif char == '"':
            quoted = not quoted
        elif not quoted and char in "[]{},":
            yield char


def _check_structure(document: str) -> None:
    depth = items = 0
    for char in _structural_characters(document):
        if char in "]}":
            depth -= 1
            if depth < 0:
                msg = "Unmatched JSON closing delimiter"
                raise ValueError(msg)
        else:
            items += 1
            if char in "[{":
                depth += 1
            if depth > MAX_JSON_DEPTH or items > MAX_JSON_ITEMS:
                msg = "Interchange JSON exceeds the nesting or item limit"
                raise ValueError(msg)


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        msg = "Duplicate JSON field in document interchange"
        raise ValueError(msg)
    return fields


def _reject_constant(_value: str) -> Never:
    msg = "Interchange JSON requires finite numbers"
    raise ValueError(msg)


def _finite_float(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        msg = "Interchange number exceeds the finite coordinate range"
        raise ValueError(msg)
    # Reject underflow, which could silently turn a negative coordinate into valid zero.
    if value == 0 and any(digit in "123456789" for digit in token.lower().partition("e")[0]):
        msg = "Interchange coordinate underflows the supported precision"
        raise ValueError(msg)
    return value


def parse_layout_document(raw: bytes) -> LayoutDocument:
    """Read original blocks and geometry, attaching the digest of the input bytes."""
    if type(raw) is not bytes:
        msg = "Interchange input must be UTF-8 bytes"
        raise TypeError(msg)
    if len(raw) > MAX_INPUT_BYTES:
        msg = "Interchange JSON exceeds the byte limit"
        raise ValueError(msg)
    document = raw.decode("utf-8")
    _check_structure(document)
    # Check duplicates while pairs are still visible. The wire model validates scalar
    # types strictly and freezes the decoded arrays as tuples.
    payload = json.loads(
        document,
        object_pairs_hook=_unique_keys,
        parse_constant=_reject_constant,
        parse_float=_finite_float,
    )
    if not isinstance(payload, dict) or "raw_bytes_sha256" in payload:
        msg = "Expected a layout object with the raw digest reserved for the adapter"
        raise ValueError(msg)
    payload["raw_bytes_sha256"] = hashlib.sha256(raw).hexdigest()
    return LayoutDocument.model_validate(payload)


def _render_block(block: LayoutBlock, start: int) -> tuple[str, ProjectedBlock]:
    row_spans: list[TextSpan] = []
    if isinstance(block, TableBlock):
        rows: list[str] = []
        offset = start
        for row in block.rows:
            rendered = "\t".join(normalize_layout_text(cell) for cell in row)
            rows.append(rendered)
            row_spans.append(TextSpan(start=offset, end=offset + len(rendered)))
            offset += len(rendered) + 1
        text = "\n".join(rows)
    else:
        text = normalize_layout_text(block.text)
    return text, ProjectedBlock(
        block_id=block.block_id,
        kind=block.kind,
        page_no=block.page_no,
        bbox=block.bbox,
        start=start,
        end=start + len(text),
        level=block.level if isinstance(block, HeadingBlock) else None,
        row_spans=tuple(row_spans),
    )


def parse_document_interchange(raw: bytes) -> NormalizedDocumentProjection:
    """Project strict UTF-8 layout JSON in its supplied reading order.

    The raw digest covers the exact received bytes. Text offsets count Unicode code points
    in the NFC rendering, with two LF characters between blocks and TSV rows inside tables.
    """
    layout = parse_layout_document(raw)
    parts: list[str] = []
    blocks: list[ProjectedBlock] = []
    offset = 0
    for block in layout.blocks:
        text, mapped = _render_block(block, offset)
        parts.append(text)
        blocks.append(mapped)
        offset = mapped.end + len(_BLOCK_SEPARATOR)
    text = _BLOCK_SEPARATOR.join(parts)
    return NormalizedDocumentProjection(
        schema_version=layout.schema_version,
        source_id=layout.source_id,
        adapter_version=layout.adapter_version,
        adapter_sha256=ADAPTER_SHA256,
        raw_bytes_sha256=layout.raw_bytes_sha256,
        nfc_text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        pages=layout.pages,
        text=text,
        blocks=tuple(blocks),
    )


def locate_span(
    projection: NormalizedDocumentProjection, start: int, end: int
) -> tuple[ProjectedBlock, ...]:
    """Find whole block mappings intersecting a nonempty half-open range of NFC text.

    A range wholly inside an inter-block separator has no original page geometry.
    """
    if (
        type(start) is not int
        or type(end) is not int
        or not 0 <= start < end <= len(projection.text)
    ):
        msg = "Expected a nonempty NFC code-point interval within the projection"
        raise ValueError(msg)
    left = bisect_right(projection.blocks, start, key=lambda block: block.end)
    right = bisect_left(projection.blocks, end, key=lambda block: block.start)
    return projection.blocks[left:right]


def span_for_block(projection: NormalizedDocumentProjection, block_id: str) -> TextSpan:
    """Find a block's exact NFC text interval, raising KeyError for an unknown original ID."""
    for block in projection.blocks:
        if block.block_id == block_id:
            return TextSpan(start=block.start, end=block.end)
    raise KeyError(block_id)
