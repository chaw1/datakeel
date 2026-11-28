# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise the versioned layout wire format and its two coordinate systems."""

import json
from hashlib import sha256

import pytest
from pydantic import ValidationError

from datakeel.core.document_interchange_models import NormalizedDocumentProjection, TextBlock
from datakeel.datasheets.document_interchange import (
    locate_span,
    parse_document_interchange,
    parse_layout_document,
    span_for_block,
)

_BOX = {"left": 5.5, "top": 7, "right": 20, "bottom": 22}
_PAGE = {"page_no": 1, "width": 120, "height": 170}


def _block(kind: str = "paragraph", block_id: str = "p", **values: object) -> dict[str, object]:
    return {"block_id": block_id, "kind": kind, "page_no": 1, "bbox": _BOX, **values}


def _wire(blocks: list[dict[str, object]] | None = None, /, **fields: object) -> bytes:
    document = {
        "schema_version": "1",
        "source_id": "sample-layout",
        "pages": [_PAGE, {**_PAGE, "page_no": 2}],
        "blocks": [_block(text="body")] if blocks is None else blocks,
        **fields,
    }
    return json.dumps(document, separators=(",", ":")).encode()


def _mixed_document() -> bytes:
    return _wire(
        [
            _block("heading", "title", text="摘要", level=1),
            _block("paragraph", "body", text="Cafe\u0301 中🦉", page_no=2),
            _block("list_item", "item", text="条目"),
            _block("code", "sample", text="x = 1\n  y"),
            _block("table", "values", rows=[["名", "值"], ["e\u0301", "二"], ["X", "3"]]),
        ],
    )


def test_projection_preserves_reading_order_and_unicode_scalar_offsets() -> None:
    """Combining accents compose, supplementary characters count once and code keeps whitespace."""
    result = parse_document_interchange(_mixed_document())
    expected = "摘要\n\nCafé 中🦉\n\n条目\n\nx = 1\n  y\n\n名\t值\né\t二\nX\t3"
    assert result.text == expected
    assert [(b.block_id, b.kind, b.page_no, b.start, b.end) for b in result.blocks] == [
        ("title", "heading", 1, 0, 2),
        ("body", "paragraph", 2, 4, 11),
        ("item", "list_item", 1, 13, 15),
        ("sample", "code", 1, 17, 26),
        ("values", "table", 1, 28, 39),
    ]
    assert result.blocks[0].level == 1
    assert result.blocks[1].bbox.model_dump() == _BOX
    assert [(p.page_no, p.width, p.height) for p in result.pages] == [(1, 120, 170), (2, 120, 170)]
    assert [(r.start, r.end) for r in result.blocks[-1].row_spans] == [(28, 31), (32, 35), (36, 39)]


def test_provenance_hashes_bind_raw_bytes_and_projected_text_independently() -> None:
    """Even geometry, canonical equivalence and JSON whitespace are visible in the raw digest."""
    first = _wire([_block(text="e\u0301")])
    second = _wire([_block(text="é", bbox={**_BOX, "top": 8})], adapter_version="layout-v1")
    # A digest that hashes a reserialized JSON object would collapse the last two inputs.
    inputs = (first, second, second + b"\n")
    projections = tuple(parse_document_interchange(raw) for raw in inputs)
    assert tuple(p.raw_bytes_sha256 for p in projections) == tuple(
        sha256(x).hexdigest() for x in inputs
    )
    assert len({p.raw_bytes_sha256 for p in projections}) == 3
    assert {p.nfc_text_sha256 for p in projections} == {sha256("é".encode()).hexdigest()}
    assert {(p.source_id, p.schema_version, p.adapter_version) for p in projections} == {
        ("sample-layout", "1", "layout-v1"),
    }
    assert parse_document_interchange(first).model_dump_json() == projections[0].model_dump_json()


def test_frozen_source_retains_pre_normalization_text_and_pins_received_bytes() -> None:
    """The original text remains inspectable independently of the NFC projection."""
    raw = _wire([_block(text="e\u0301")])
    source = parse_layout_document(raw)
    assert source.raw_bytes_sha256 == sha256(raw).hexdigest()
    block = source.blocks[0]
    assert isinstance(block, TextBlock)
    assert block.text == "e\u0301"
    assert parse_document_interchange(raw).text == "é"
    with pytest.raises(ValidationError, match="frozen"):
        block.text = "new"


def test_block_lookup_and_span_lookup_agree_across_page_and_separator_boundaries() -> None:
    """A character interval locates whole source boxes; paragraph joins have no original box."""
    projection = parse_document_interchange(_mixed_document())
    for block in projection.blocks:
        interval = span_for_block(projection, block.block_id)
        assert (interval.start, interval.end) == (block.start, block.end)
        assert locate_span(projection, interval.start, interval.end) == (block,)
    assert locate_span(projection, 1, 5) == projection.blocks[:2]
    assert locate_span(projection, 2, 4) == ()
    assert locate_span(projection, 2, 5) == (projection.blocks[1],)
    assert locate_span(projection, 10, 11)[0].block_id == "body"
    with pytest.raises(KeyError, match="absent"):
        span_for_block(projection, "absent")


@pytest.mark.parametrize(("start", "end"), [(-1, 1), (0, 0), (2, 1), (0, 5), (False, 2), (0, True)])
def test_span_lookup_rejects_invalid_offsets(start: int, end: int) -> None:
    """Only nonempty in-bounds half-open intervals of integer code-point offsets are valid."""
    projection = parse_document_interchange(_wire())
    with pytest.raises(ValueError, match=r".+"):
        locate_span(projection, start, end)


def test_projection_contract_is_frozen_and_round_trips() -> None:
    """Persisted provenance round-trips with nested immutable coordinates and an exact schema."""
    result = parse_document_interchange(_mixed_document())
    assert NormalizedDocumentProjection.model_validate_json(result.model_dump_json()) == result
    with pytest.raises(ValidationError, match="frozen"):
        result.source_id = "replace"
    with pytest.raises(ValidationError, match="frozen"):
        result.blocks[0].bbox.top = 0
    with pytest.raises(ValidationError, match="extra_forbidden"):
        NormalizedDocumentProjection.model_validate({**result.model_dump(), "extra": "unknown"})


@pytest.mark.parametrize("field", ["adapter_sha256", "nfc_text_sha256"])
def test_projection_replay_validates_digests(field: str) -> None:
    """A well-formed but incorrect digest invalidates the serialized projection."""
    projection = parse_document_interchange(_mixed_document())
    wire = json.dumps({**projection.model_dump(), field: "0" * 64})
    with pytest.raises(ValidationError, match=r"(?i)(digest|fingerprint)"):
        NormalizedDocumentProjection.model_validate_json(wire)


def test_projection_replay_requires_recorded_adapter_fingerprint() -> None:
    """A stored layout cannot inherit the current process's fingerprint when the field is absent."""
    projection = parse_document_interchange(_mixed_document())
    with pytest.raises(ValidationError, match="adapter_sha256"):
        NormalizedDocumentProjection.model_validate_json(
            projection.model_dump_json(exclude={"adapter_sha256"})
        )


@pytest.mark.parametrize(
    ("original", "replacement"),
    [
        ("é", "e\u0301"),
        ("摘要\n\n", "摘要  "),
        ("名\t值\n", "名\t值 "),
    ],
)
def test_projection_replay_checks_normalization_and_separators(
    original: str, replacement: str
) -> None:
    """A digest of altered text cannot validate the original layout map."""
    projection = parse_document_interchange(_mixed_document())
    text = projection.text.replace(original, replacement)
    wire = json.dumps(
        {
            **projection.model_dump(),
            "text": text,
            "nfc_text_sha256": sha256(text.encode()).hexdigest(),
        }
    )
    with pytest.raises(ValidationError, match=r"(?i)(normalization|separate|row spans)"):
        NormalizedDocumentProjection.model_validate_json(wire)


@pytest.mark.parametrize(
    ("block_index", "change"),
    [
        (0, {"end": 1}),
        (1, {"block_id": "title"}),
        (1, {"page_no": 3}),
        (1, {"bbox": {**_BOX, "right": 121}}),
        (4, {"row_spans": [{"start": 28, "end": 39}]}),
        (4, {"row_spans": [{"start": 28, "end": 30}, {"start": 33, "end": 39}]}),
    ],
)
def test_projection_replay_rejects_invalid_locations(
    block_index: int, change: dict[str, object]
) -> None:
    """Changing page references, block ranges or row breaks invalidates the stored source map."""
    projection = parse_document_interchange(_mixed_document())
    blocks = [block.model_dump() for block in projection.blocks]
    blocks[block_index].update(change)
    wire = json.dumps({**projection.model_dump(), "blocks": blocks})
    with pytest.raises(ValidationError):
        NormalizedDocumentProjection.model_validate_json(wire)


@pytest.mark.parametrize(
    ("text", "header_end", "row_start"),
    [
        ("h1\th2\nv ", 5, 6),
        ("h1\th2\n\r\t", 5, 6),
        ("h11\th2\n\t", 6, 7),
    ],
)
def test_projection_replay_validates_table_shape(
    text: str, header_end: int, row_start: int
) -> None:
    """Even with a matching digest and intact spans, TSV rows must meet the wire contract."""
    projection = parse_document_interchange(
        _wire([_block("table", rows=[["h1", "h2"], ["v", ""]])])
    )
    block = {
        **projection.blocks[0].model_dump(),
        "row_spans": [{"start": 0, "end": header_end}, {"start": row_start, "end": len(text)}],
    }
    wire = json.dumps(
        {
            **projection.model_dump(),
            "text": text,
            "nfc_text_sha256": sha256(text.encode()).hexdigest(),
            "blocks": [block],
        }
    )
    with pytest.raises(ValidationError):
        NormalizedDocumentProjection.model_validate_json(wire)


@pytest.mark.parametrize(
    "fields",
    [
        {"schema_version": "2"},
        {"schema_version": 1},
        {"adapter_version": "layout-v2"},
        {"unknown": None},
        {"raw_bytes_sha256": "0" * 64},
        {"source_id": ""},
        {"source_id": " \t\n"},
        {"source_id": "\ud800"},
        {"source_id": 123},
        {"pages": []},
        {"pages": [{**_PAGE, "page_no": 0}]},
        {"pages": [_PAGE, _PAGE]},
        {"pages": [_PAGE, {**_PAGE, "page_no": 3}]},
        {"pages": [{**_PAGE, "page_no": True}]},
        {"pages": [{**_PAGE, "width": "120"}]},
        {"pages": [{**_PAGE, "height": 0}]},
        {"pages": [{**_PAGE, "rotation": 90}]},
    ],
)
def test_parser_rejects_invalid_envelope_and_page_metadata(fields: dict[str, object]) -> None:
    """Version, identity, page numbering, dimensions and unknown keys are strictly checked."""
    with pytest.raises(ValueError, match=r".+"):
        parse_document_interchange(_wire(**fields))


@pytest.mark.parametrize(
    "blocks",
    [
        [],
        [_block(text="one"), _block(text="two")],
        [_block("paragraph", " ", text="text")],
        [_block("photo", text="unknown")],
        [_block("heading", text="heading")],
        [_block("heading", level=0, text="heading")],
        [_block("heading", level=7, text="heading")],
        [_block("heading", level=True, text="heading")],
        [_block()],
        [_block(text="")],
        [_block(text=73)],
        [_block(text="unpaired\udc00")],
        [_block(text="A", page_no=0)],
        [_block(text="A", page_no=3)],
        [_block(text="A", page_no="1")],
        [_block(text="A", level=1)],
        [_block(text="A", bbox={"left": 0})],
        [_block(text="A", bbox={**_BOX, "z": 0})],
        [_block(text="A", bbox={**_BOX, "left": -1})],
        [_block(text="A", bbox={**_BOX, "left": 21})],
        [_block(text="A", bbox={**_BOX, "top": 22})],
        [_block(text="A", bbox={**_BOX, "right": 121})],
        [_block(text="A", bbox={**_BOX, "bottom": 171})],
        [_block(text="A", bbox={**_BOX, "right": float("inf")})],
        [_block(text="A", bbox={**_BOX, "left": float("nan")})],
        [_block("table", rows=[])],
        [_block("table", rows=[()])],
        [_block("table", rows=[["head"], ["row", "extra"]])],
        [_block("table", rows=[["head"], [""]])],
        [_block("table", rows=[["head"], ["new\nrow"]])],
        [_block("table", rows=[["head"], ["new\rcell"]])],
        [_block("table", rows=[["head"], ["extra\tcolumn"]])],
        [_block("table", rows=[["head"], [1]])],
    ],
)
def test_parser_rejects_invalid_block_shape_or_geometry(blocks: list[dict[str, object]]) -> None:
    """Each block has its declared structure and a rectangle on an existing page."""
    with pytest.raises(ValueError, match=r".+"):
        parse_document_interchange(_wire(blocks))


@pytest.mark.parametrize(
    "raw",
    [
        b"\xff",
        b"null",
        b"[]",
        b"{",
        _wire() + b" {}",
        _wire().replace(b'"page_no":1', b'"page_no":0,"page_no":1'),
        _wire().replace(b'"source_id":', rb'"source_id":"first","source\u005fid":'),
        _wire().replace(b'"width":120', b'"width":1e999'),
        _wire().replace(b'"left":5.5', b'"left":-1e-999'),
        _wire().decode().encode("utf-16"),
    ],
)
def test_parser_rejects_malformed_or_ambiguous_json(raw: bytes) -> None:
    """The identical input must have a single strict UTF-8 JSON interpretation."""
    with pytest.raises(ValueError, match=r".+"):
        parse_document_interchange(raw)


def test_depth_guard_ignores_brackets_and_quotes_inside_text() -> None:
    """Only JSON structural characters outside strings count toward the nesting limit."""
    text = '\\"' + "[{" * 80 + "}" * 80
    assert parse_document_interchange(_wire([_block(text=text)])).text == text
    deep = b"[" * 2048 + b"0" + b"]" * 2048
    with pytest.raises(ValueError, match=r"(?i)(nest|depth)"):
        parse_document_interchange(deep)


def test_byte_cap_checks_the_exact_input_size_before_discarding_whitespace() -> None:
    """A single padding byte across the documented limit invalidates an otherwise valid layout."""
    raw = _wire().ljust(2 * 1024 * 1024, b" ")
    assert parse_document_interchange(raw).text == "body"
    with pytest.raises(ValueError, match=r"(?i)(byte|size|limit)"):
        parse_document_interchange(raw + b" ")


@pytest.mark.parametrize(
    "block",
    [
        _block(text="x" * 262_145),
        _block("table", rows=[["x" * 16_385]]),
        _block("table", rows=[["x"] * 129]),
        _block("table", rows=[["x"]] * 4097),
    ],
    ids=["text-size", "cell-size", "column-count", "row-count"],
)
def test_parser_rejects_excessive_text_or_table_size(block: dict[str, object]) -> None:
    """Content shape limits apply inside the byte and nesting caps."""
    with pytest.raises(ValueError, match=r".+"):
        parse_document_interchange(_wire([block]))


def test_parser_rejects_excessive_items_in_a_shallow_rectangular_table() -> None:
    """A dense table of short strings can exhaust the document item cap below the byte cap."""
    raw = _wire([_block("table", rows=[["x"] * 128] * 600)])
    with pytest.raises(ValueError, match=r"(?i)(item|limit|budget)"):
        parse_document_interchange(raw)


def test_combining_sequence_limit_applies_before_composition() -> None:
    """A bounded run can compose while one further combining mark is rejected."""
    text = "a" + "\u0301" * 64
    assert parse_document_interchange(_wire([_block(text=text)])).text == "á" + "\u0301" * 63
    with pytest.raises(ValueError, match=r"(?i)(combin|limit|normaliz)"):
        parse_document_interchange(_wire([_block(text=text + "\u0301")]))
