# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Verify rendered chunk budgets, heading scope and exact NFC source witnesses."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from datakeel.datasheets import document_chunking
from datakeel.datasheets.document_chunking import chunk_document
from datakeel.datasheets.document_interchange import parse_document_interchange

if TYPE_CHECKING:
    from datakeel.core.document_interchange_models import HybridChunk, NormalizedDocumentProjection


def _block(
    block_id: str,
    kind: str,
    content: str | list[list[str]],
    *,
    level: int | None = None,
    page: int = 1,
) -> dict[str, object]:
    block: dict[str, object] = {
        "block_id": block_id,
        "kind": kind,
        "page_no": page,
        "bbox": {"left": 2, "top": 3, "right": 4, "bottom": 6},
        "rows" if kind == "table" else "text": content,
    }
    if level is not None:
        block["level"] = level
    return block


def _project(*blocks: dict[str, object]) -> NormalizedDocumentProjection:
    wire = {
        "schema_version": "1",
        "source_id": "fixture",
        "pages": [{"page_no": page, "width": 20, "height": 30} for page in (1, 2)],
        "blocks": blocks,
    }
    return parse_document_interchange(json.dumps(wire, ensure_ascii=False).encode())


def _check_sources(doc: NormalizedDocumentProjection, chunks: tuple[HybridChunk, ...]) -> None:
    for chunk in chunks:
        assert chunk.text == "".join(doc.text[s.start : s.end] for s in chunk.source_spans)
        assert chunk.token_estimate == len(chunk.text.encode("utf-8"))
        assert chunk.source_id == doc.source_id
        assert chunk.raw_bytes_sha256 == doc.raw_bytes_sha256
        assert chunk.nfc_text_sha256 == doc.nfc_text_sha256
        assert chunk.adapter_version == doc.adapter_version
        assert chunk.adapter_sha256 == doc.adapter_sha256
        intersects = [
            block
            for block in doc.blocks
            if any(s.start < block.end and block.start < s.end for s in chunk.source_spans)
        ]
        assert chunk.page_numbers == tuple(sorted({b.page_no for b in intersects}))
        assert chunk.block_types == tuple(dict.fromkeys(b.kind for b in intersects))


def test_heading_paths_retain_parents_replace_siblings_and_reset_at_top_level() -> None:
    """Heading levels and page transitions preserve their logical scope."""
    doc = _project(
        _block("pre", "paragraph", "Preface"),
        _block("root", "heading", "一章", level=1),
        _block("sub", "heading", "Cafe\u0301", level=3),
        _block("item", "list_item", "item"),
        _block("sample", "code", "x = 1\n", page=2),
        _block("sibling", "heading", "第二节", level=2, page=2),
        _block("next", "heading", "二章", level=1, page=2),
    )
    chunks = chunk_document(doc)
    assert [c.heading_path for c in chunks] == [
        (),
        ("一章",),
        ("一章", "Café"),
        ("一章", "第二节"),
        ("二章",),
    ]
    assert chunks[2].text == "Café\n\nitem\n\nx = 1\n"
    assert chunks[2].block_types == ("heading", "list_item", "code")
    assert chunks[2].page_numbers == (1, 2)
    assert all(c.table_integrity == "none" for c in chunks)
    _check_sources(doc, chunks)


def test_paragraphs_pack_whole_and_include_real_separators_inside_both_limits() -> None:
    """Two short paragraphs share a chunk exactly when both budgets allow the separators."""
    doc = _project(
        _block("a", "paragraph", "甲"),
        _block("b", "paragraph", "bb", page=2),
        _block("c", "paragraph", "cccc", page=2),
    )
    chunks = chunk_document(doc, max_chars=5, max_tokens=7)
    assert [(c.text, c.page_numbers) for c in chunks] == [("甲\n\nbb", (1, 2)), ("cccc", (2,))]
    _check_sources(doc, chunks)
    smaller = chunk_document(doc, max_chars=5, max_tokens=6)
    assert [c.text for c in smaller] == ["甲", "bb", "cccc"]


@pytest.mark.parametrize(
    ("chars", "tokens", "pieces"),
    [
        (2, 100, ["é猫", "🙂 ", "ab"]),
        (100, 4, ["é", "猫", "🙂", " ab"]),
        (3, 5, ["é猫", "🙂 ", "ab"]),
    ],
)
def test_oversized_prose_preserves_nfc_characters_and_whitespace(
    chars: int, tokens: int, pieces: list[str]
) -> None:
    """Every code point survives cuts driven by either limit."""
    doc = _project(_block("p", "paragraph", "e\u0301猫🙂 ab"))
    chunks = chunk_document(doc, max_chars=chars, max_tokens=tokens)
    assert [c.text for c in chunks] == pieces
    assert all(len(c.text) <= chars and c.token_estimate <= tokens for c in chunks)
    assert "".join(c.text for c in chunks) == doc.text
    assert chunks == chunk_document(doc, max_chars=chars, max_tokens=tokens)
    _check_sources(doc, chunks)


def test_table_at_exact_budget_remains_whole_with_heading_context() -> None:
    """A complete table occupies one standalone chunk at the exact budget."""
    doc = _project(
        _block("h", "heading", "标", level=1),
        _block("t", "table", [["H", "I"], ["A", "B"]], page=2),
        _block("p", "paragraph", "tail", page=2),
    )
    chunks = chunk_document(doc, max_chars=7, max_tokens=7)
    assert [c.table_integrity for c in chunks] == ["none", "whole", "none"]
    assert all(c.heading_path == ("标",) for c in chunks)
    assert chunks[1].text == "H\tI\nA\tB"
    assert chunks[1].page_numbers == (2,)
    assert len(chunks[1].source_spans) == 1
    _check_sources(doc, chunks)


@pytest.mark.parametrize(("chars", "tokens"), [(11, 100), (100, 13)])
def test_large_table_repeats_original_header_and_maps_only_selected_rows(
    chars: int, tokens: int
) -> None:
    """Two-row fragments preserve source offsets for repeated and noncontiguous slices."""
    rows = [["列", "X"], ["a", "1"], ["b", "2"], ["c", "3"], ["d", "4"], ["e", "5"]]
    doc = _project(_block("t", "table", rows, page=2))
    chunks = chunk_document(doc, max_chars=chars, max_tokens=tokens)
    assert [c.text for c in chunks] == ["列\tX\na\t1\nb\t2", "列\tX\nc\t3\nd\t4", "列\tX\ne\t5"]
    assert all(c.table_integrity == "row_split" for c in chunks)
    assert all(len(c.text) <= chars and c.token_estimate <= tokens for c in chunks)
    assert [(s.start, s.end) for s in chunks[1].source_spans] == [(0, 3), (11, 19)]
    assert [row for c in chunks for row in c.text.split("\n")[1:]] == [
        "\t".join(cells) for cells in rows[1:]
    ]
    assert chunks == chunk_document(doc, max_chars=chars, max_tokens=tokens)
    _check_sources(doc, chunks)


@pytest.mark.parametrize(
    ("rows", "chars", "tokens"),
    [
        ([["long-header"]], 4, 100),
        ([["H"], ["ok"], ["long-row"]], 7, 100),
        ([["列"], ["数"]], 100, 6),
    ],
)
def test_atomic_rows_and_headers_reject_unrepresentable_table_budgets(
    rows: list[list[str]], chars: int, tokens: int
) -> None:
    """An impossible budget fails without truncating a header or splitting a row."""
    doc = _project(_block("t", "table", rows))
    with pytest.raises(ValueError, match="Table header"):
        chunk_document(doc, max_chars=chars, max_tokens=tokens)


def test_token_budget_rejects_unrepresentable_scalar() -> None:
    """A multibyte code point cannot be partially encoded in a chunk."""
    doc = _project(_block("p", "paragraph", "a🙂"))
    with pytest.raises(ValueError, match="character exceeds"):
        chunk_document(doc, max_tokens=3)


@pytest.mark.parametrize(("chars", "tokens"), [(0, 3), (1, -1), (True, 4), (3, False), (2.5, 4)])
def test_invalid_budget_is_rejected(chars: int, tokens: int) -> None:
    """Reject zero, negative, boolean and fractional budgets."""
    with pytest.raises(ValueError, match="positive integers"):
        chunk_document(_project(_block("p", "paragraph", "x")), max_chars=chars, max_tokens=tokens)


def test_output_count_limit_is_checked_before_return(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bound materialized chunk objects when callers choose a tiny budget."""
    monkeypatch.setattr(document_chunking, "MAX_CHUNKS", 2)
    with pytest.raises(ValueError, match="chunk count"):
        chunk_document(_project(_block("p", "paragraph", "abc")), max_chars=1)


def test_repeated_table_headers_and_breadcrumbs_count_toward_output_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Repeated context consumes the same total budget as original source bytes."""
    doc = _project(
        _block("h", "heading", "H", level=1),
        _block("t", "table", [["中"], ["A"], ["B"]]),
    )
    monkeypatch.setattr(document_chunking, "MAX_OUTPUT_TEXT_BYTES", 14)
    # 2 bytes for heading text + breadcrumb; 6 bytes per table chunk including its breadcrumb.
    assert len(chunk_document(doc, max_chars=3)) == 3
    monkeypatch.setattr(document_chunking, "MAX_OUTPUT_TEXT_BYTES", 13)
    with pytest.raises(ValueError, match="UTF-8 text limit"):
        chunk_document(doc, max_chars=3)


@pytest.mark.parametrize(
    ("kind", "content", "chars", "tokens", "expected"),
    [
        ("paragraph", "é\n\n汉字文", 12, 9, ["é\n\n", "汉字文"]),
        ("code", "a()\nxyz()", 6, 10, ["a()\n", "xyz()"]),
        ("paragraph", "é\r\n\r\nabc", 8, 8, ["é\r\n\r\n", "abc"]),
        ("paragraph", "a\n\nxxxx🙂", 20, 7, ["a\n\n", "xxxx", "🙂"]),
    ],
)
def test_oversized_block_prefers_internal_breaks_that_leave_a_suffix(
    kind: str, content: str, chars: int, tokens: int, expected: list[str]
) -> None:
    """Retain entire logical paragraphs or code lines when a whole block exceeds budget."""
    doc = _project(_block("body", kind, content))
    chunks = chunk_document(doc, max_chars=chars, max_tokens=tokens)
    assert [c.text for c in chunks] == expected
    _check_sources(doc, chunks)
