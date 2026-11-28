# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Pack a layout projection into bounded, directly traceable chunks."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from datakeel.core.context_tokens import estimate_tokens
from datakeel.core.document_interchange_models import HybridChunk, TextSpan

if TYPE_CHECKING:
    from collections.abc import Iterator

    from datakeel.core.document_interchange_models import (
        BlockKind,
        NormalizedDocumentProjection,
        ProjectedBlock,
        TableIntegrity,
    )

MAX_CHUNKS = 8192
MAX_OUTPUT_TEXT_BYTES = 16 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class _Budget:
    chars: int
    tokens: int

    def fits(self, chars: int, tokens: int) -> bool:
        return chars <= self.chars and tokens <= self.tokens


def _prose_pieces(
    text: str, block: ProjectedBlock, budget: _Budget
) -> Iterator[tuple[TextSpan, int]]:
    """Prefer paragraph breaks (line breaks for code), tracking their prefix byte cost."""
    left = preferred = block.start
    tokens = preferred_tokens = 0
    delimiters = ("\n",) if block.kind == "code" else ("\n\n", "\n\r\n")
    for index in range(block.start, block.end):
        cost = estimate_tokens(text[index])
        if cost > budget.tokens:
            msg = "A source character exceeds the token budget"
            raise ValueError(msg)
        if not budget.fits(index + 1 - left, tokens + cost) and left < preferred:
            yield TextSpan(start=left, end=preferred), preferred_tokens
            left = preferred
            tokens -= preferred_tokens
        if not budget.fits(index + 1 - left, tokens + cost):
            yield TextSpan(start=left, end=index), tokens
            left, tokens = index, 0
        tokens += cost
        if text.endswith(delimiters, left, index + 1):
            preferred = index + 1
            preferred_tokens = tokens
    yield TextSpan(start=left, end=block.end), tokens


def _table_groups(
    text: str, rows: tuple[TextSpan, ...], budget: _Budget
) -> Iterator[tuple[tuple[TextSpan, ...], int]]:
    """Partition complete data rows; map each repeated header to its original text."""
    header = rows[0]
    header_chars = header.end - header.start
    header_tokens = estimate_tokens(text[header.start : header.end])
    if len(rows) == 1:
        msg = "Table header exceeds the chunk budget"
        raise ValueError(msg)

    first = rows[1].start
    previous = first
    tokens = header_tokens
    for row in rows[1:]:
        row_tokens = 1 + estimate_tokens(text[row.start : row.end])
        if not budget.fits(header_chars + 1 + row.end - row.start, header_tokens + row_tokens):
            msg = "Table header and one complete row exceed the chunk budget"
            raise ValueError(msg)
        if not budget.fits(header_chars + 1 + row.end - first, tokens + row_tokens):
            yield _table_spans(header, first, previous), tokens
            first, tokens = row.start, header_tokens
        tokens += row_tokens
        previous = row.end
    yield _table_spans(header, first, previous), tokens


def _table_spans(header: TextSpan, first: int, end: int) -> tuple[TextSpan, ...]:
    if first == header.end + 1:
        return (TextSpan(start=header.start, end=end),)
    # The LF before the selected data row is present in the source as well.
    return header, TextSpan(start=first - 1, end=end)


class _Chunker:
    def __init__(self, projection: NormalizedDocumentProjection, budget: _Budget) -> None:
        self.projection = projection
        self.budget = budget
        self.chunks: list[HybridChunk] = []
        self.output_bytes = 0
        self.pending: list[ProjectedBlock] = []
        self.pending_tokens = 0
        self.headings: list[tuple[int, str, int]] = []
        self.heading_path: tuple[str, ...] = ()
        self.heading_bytes = 0

    def add_block(self, block: ProjectedBlock) -> None:
        if block.kind in ("heading", "table"):
            self.flush()
        if block.kind == "heading":
            self._set_heading(block)
        tokens = estimate_tokens(self.projection.text[block.start : block.end])
        if block.kind == "table":
            self._table(block, tokens)
        else:
            self._prose(block, tokens)

    def _set_heading(self, block: ProjectedBlock) -> None:
        if block.level is None:
            msg = "A heading requires a level"
            raise ValueError(msg)
        while self.headings and self.headings[-1][0] >= block.level:
            self.headings.pop()
        title = self.projection.text[block.start : block.end]
        self.headings.append((block.level, title, estimate_tokens(title)))
        self.heading_path = tuple(title for _, title, _ in self.headings)
        self.heading_bytes = sum(size for _, _, size in self.headings)

    def _prose(self, block: ProjectedBlock, tokens: int) -> None:
        if self.pending:
            gap = block.start - self.pending[-1].end  # Inter-block separators are ASCII LFs.
            total = self.pending_tokens + gap + tokens
            if self.budget.fits(block.end - self.pending[0].start, total):
                self.pending.append(block)
                self.pending_tokens = total
                return
            self.flush()
        if self.budget.fits(block.end - block.start, tokens):
            self.pending.append(block)
            self.pending_tokens = tokens
            return
        for span, cost in _prose_pieces(self.projection.text, block, self.budget):
            self._emit((span,), (block.kind,), (block.page_no,), "none", cost)

    def flush(self) -> None:
        if self.pending:
            span = TextSpan(start=self.pending[0].start, end=self.pending[-1].end)
            kinds: dict[BlockKind, None] = dict.fromkeys(block.kind for block in self.pending)
            pages = tuple(sorted({block.page_no for block in self.pending}))
            self._emit((span,), tuple(kinds), pages, "none", self.pending_tokens)
            self.pending.clear()
            self.pending_tokens = 0

    def _table(self, block: ProjectedBlock, tokens: int) -> None:
        if self.budget.fits(block.end - block.start, tokens):
            span = TextSpan(start=block.start, end=block.end)
            self._emit((span,), ("table",), (block.page_no,), "whole", tokens)
            return
        for spans, cost in _table_groups(self.projection.text, block.row_spans, self.budget):
            self._emit(spans, ("table",), (block.page_no,), "row_split", cost)

    def _emit(
        self,
        spans: tuple[TextSpan, ...],
        kinds: tuple[BlockKind, ...],
        pages: tuple[int, ...],
        integrity: TableIntegrity,
        tokens: int,
    ) -> None:
        self.output_bytes += tokens + self.heading_bytes
        if len(self.chunks) >= MAX_CHUNKS or self.output_bytes > MAX_OUTPUT_TEXT_BYTES:
            msg = "Chunk output exceeds the chunk count or total UTF-8 text limit"
            raise ValueError(msg)
        doc = self.projection
        chunk = HybridChunk(
            source_id=doc.source_id,
            raw_bytes_sha256=doc.raw_bytes_sha256,
            adapter_version=doc.adapter_version,
            adapter_sha256=doc.adapter_sha256,
            nfc_text_sha256=doc.nfc_text_sha256,
            text="".join(doc.text[span.start : span.end] for span in spans),
            heading_path=self.heading_path,
            block_types=kinds,
            source_spans=spans,
            page_numbers=pages,
            table_integrity=integrity,
            token_estimate=tokens,
        )
        self.chunks.append(chunk)


def chunk_document(
    projection: NormalizedDocumentProjection, *, max_chars: int = 1024, max_tokens: int = 4096
) -> tuple[HybridChunk, ...]:
    """Pack whole blocks by heading and split oversized blocks under both text budgets.

    Token costs use the provider-neutral UTF-8 byte estimate. Heading breadcrumbs are
    separate metadata. An unrepresentable character, row or output raises ValueError.
    """
    if any(type(value) is not int or value < 1 for value in (max_chars, max_tokens)):
        msg = "Chunk budgets must be positive integers"
        raise ValueError(msg)
    chunker = _Chunker(projection, _Budget(max_chars, max_tokens))
    for block in projection.blocks:
        chunker.add_block(block)
    chunker.flush()
    return tuple(chunker.chunks)
