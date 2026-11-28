# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Frozen contracts for a bounded layout interchange and its NFC evidence coordinates."""

import hashlib
import unicodedata
from collections.abc import Sequence
from itertools import pairwise
from typing import Annotated, Literal, Self

from pydantic import Field, field_validator, model_validator

from datakeel.core.models import BoundaryModel

MAX_PAGES = 1024
MAX_BLOCKS = 8192
MAX_ROWS = 4096
MAX_COLS = 128
MAX_PROJECTED_CHARS = 4 * 1024 * 1024
MAX_COMBINING_RUN = 64
_MAX_DIMENSION = 10_000_000
_ADAPTER_PROFILE = (
    f"layout-v1|UCD-{unicodedata.unidata_version}|NFC|blocks=LF,LF|cells=TAB|rows=LF"
    "|header=first-row|geometry=top-left|offsets=unicode-scalar-half-open"
)
ADAPTER_SHA256 = hashlib.sha256(_ADAPTER_PROFILE.encode("ascii")).hexdigest()

Identifier = Annotated[str, Field(strict=True, max_length=256, pattern=r"\S")]
Digest = Annotated[str, Field(strict=True, pattern=r"^[0-9a-f]{64}$")]
PageNumber = Annotated[int, Field(strict=True, ge=1, le=MAX_PAGES)]
Coordinate = Annotated[float, Field(strict=True, ge=0, le=_MAX_DIMENSION, allow_inf_nan=False)]
Dimension = Annotated[float, Field(strict=True, gt=0, le=_MAX_DIMENSION, allow_inf_nan=False)]
Level = Annotated[int, Field(strict=True, ge=1, le=6)]
Prose = Annotated[str, Field(strict=True, min_length=1, max_length=262_144)]
Cell = Annotated[str, Field(strict=True, max_length=16_384, pattern=r"^[^\r\n\t]*$")]
Cells = Annotated[tuple[Cell, ...], Field(min_length=1, max_length=MAX_COLS)]
Offset = Annotated[int, Field(strict=True, ge=0, le=MAX_PROJECTED_CHARS)]
BlockKind = Literal["heading", "paragraph", "table", "list_item", "code"]
TableIntegrity = Literal["none", "whole", "row_split"]


def normalize_layout_text(text: str) -> str:
    """Bound canonical reordering work before establishing NFC character coordinates."""
    if text.isascii():
        return text
    run = 0
    for char in text:
        for part in unicodedata.normalize("NFD", char):
            run = run + 1 if unicodedata.combining(part) else 0
            if run > MAX_COMBINING_RUN:
                msg = "Combining character run exceeds the layout limit"
                raise ValueError(msg)
    return unicodedata.normalize("NFC", text)


class PageBox(BoundaryModel):
    """Describe the original page in producer-supplied, top-left-origin units."""

    page_no: PageNumber
    width: Dimension
    height: Dimension


class BoundingBox(BoundaryModel):
    """Locate the whole source block on its declared page."""

    left: Coordinate
    top: Coordinate
    right: Coordinate
    bottom: Coordinate

    @model_validator(mode="after")
    def check_area(self) -> Self:
        """Require a positive area in the top-left coordinate system."""
        if self.left >= self.right or self.top >= self.bottom:
            msg = "A bounding box must have positive width and height"
            raise ValueError(msg)
        return self


class _LocatedBlock(BoundaryModel):
    block_id: Identifier
    page_no: PageNumber
    bbox: BoundingBox


class HeadingBlock(_LocatedBlock):
    """Attach a heading level and original text to a source location."""

    kind: Literal["heading"]
    level: Level
    text: Prose


class TextBlock(_LocatedBlock):
    """Preserve prose, list item or code text in reading order."""

    kind: Literal["paragraph", "list_item", "code"]
    text: Prose


class TableBlock(_LocatedBlock):
    """Store rectangular, unmerged cells with the first row as the header."""

    kind: Literal["table"]
    rows: tuple[Cells, ...] = Field(min_length=1, max_length=MAX_ROWS)

    @model_validator(mode="after")
    def check_rows(self) -> Self:
        """Require aligned columns and an addressable text range for every row."""
        columns = len(self.rows[0])
        if any(len(row) != columns or not any(row) for row in self.rows):
            msg = "Every table row needs the same column count and a nonempty cell"
            raise ValueError(msg)
        return self


LayoutBlock = Annotated[HeadingBlock | TextBlock | TableBlock, Field(discriminator="kind")]


def _check_layout(pages: tuple[PageBox, ...], blocks: Sequence[_LocatedBlock]) -> None:
    if any(page.page_no != i for i, page in enumerate(pages, 1)):
        msg = "Declare pages in consecutive order starting at one"
        raise ValueError(msg)
    if len({block.block_id for block in blocks}) != len(blocks):
        msg = "Block IDs must be unique within a document"
        raise ValueError(msg)
    for block in blocks:
        if block.page_no > len(pages):
            msg = "Block refers to an undeclared page"
            raise ValueError(msg)
        page = pages[block.page_no - 1]
        if block.bbox.right > page.width or block.bbox.bottom > page.height:
            msg = "Bounding box exceeds its page geometry"
            raise ValueError(msg)


class _DocumentIdentity(BoundaryModel):
    source_id: Identifier
    adapter_version: Literal["layout-v1"] = "layout-v1"


class LayoutDocumentInput(_DocumentIdentity):
    """Describe the versioned input wire schema in original reading order."""

    schema_version: Literal["1"]
    pages: tuple[PageBox, ...] = Field(min_length=1, max_length=MAX_PAGES)
    blocks: tuple[LayoutBlock, ...] = Field(min_length=1, max_length=MAX_BLOCKS)

    @model_validator(mode="after")
    def check_geometry(self) -> Self:
        """Bind each unique source block to a declared page rectangle."""
        _check_layout(self.pages, self.blocks)
        return self


class LayoutDocument(LayoutDocumentInput):
    """Pin the original text, cells and geometry to the received interchange bytes."""

    raw_bytes_sha256: Digest


class TextSpan(BoundaryModel):
    """Address a nonempty half-open interval of Unicode scalars in the NFC projection."""

    start: Offset
    end: Offset

    @model_validator(mode="after")
    def check_order(self) -> Self:
        """Reject empty and reversed text intervals."""
        if self.start >= self.end:
            msg = "Text spans require start < end"
            raise ValueError(msg)
        return self


class ProjectedBlock(_LocatedBlock, TextSpan):
    """Map one NFC block interval back to its original page geometry."""

    kind: BlockKind
    level: Level | None = None
    row_spans: tuple[TextSpan, ...] = Field(default=(), max_length=MAX_ROWS)

    @model_validator(mode="after")
    def check_kind(self) -> Self:
        """Give headings a level and tables a complete, LF-separated sequence of rows."""
        if (self.kind == "heading") != (self.level is not None):
            msg = "Only headings carry a level"
            raise ValueError(msg)
        if (self.kind == "table") != bool(self.row_spans):
            msg = "Only tables carry row spans"
            raise ValueError(msg)
        if self.row_spans:
            cursor = self.start
            for row in self.row_spans:
                if row.start != cursor:
                    msg = "Table row spans must be separated by one LF"
                    raise ValueError(msg)
                cursor = row.end + 1
            if cursor - 1 != self.end:
                msg = "Table row spans must cover the table"
                raise ValueError(msg)
        return self


class _ProjectionIdentity(_DocumentIdentity):
    raw_bytes_sha256: Digest
    nfc_text_sha256: Digest
    adapter_sha256: Digest

    @field_validator("adapter_sha256")
    @classmethod
    def check_adapter(cls, value: str) -> str:
        """Require the fingerprint of this adapter's projection profile and Unicode tables."""
        if value != ADAPTER_SHA256:
            msg = "Unsupported layout adapter fingerprint"
            raise ValueError(msg)
        return value


class NormalizedDocumentProjection(_ProjectionIdentity):
    """Bind NFC offsets to text bytes and page rectangles to the original interchange bytes."""

    schema_version: Literal["1"]
    pages: tuple[PageBox, ...] = Field(min_length=1, max_length=MAX_PAGES)
    text: str = Field(strict=True, min_length=1, max_length=MAX_PROJECTED_CHARS)
    blocks: tuple[ProjectedBlock, ...] = Field(min_length=1, max_length=MAX_BLOCKS)

    @model_validator(mode="after")
    def check_source_map(self) -> Self:
        """Verify stored text identity, block coverage and exact table row breaks on replay."""
        _check_layout(self.pages, self.blocks)
        if (
            hashlib.sha256(self.text.encode("utf-8")).hexdigest() != self.nfc_text_sha256
            or normalize_layout_text(self.text) != self.text
        ):
            msg = "Projection text does not match its NFC digest or normalization"
            raise ValueError(msg)
        cursor = 0
        for block in self.blocks:
            if block.start != cursor or block.end > len(self.text):
                msg = "Invalid block span in projection text"
                raise ValueError(msg)
            if cursor and self.text[cursor - 2 : cursor] != "\n\n":
                msg = "Projected blocks must be separated by two LF characters"
                raise ValueError(msg)
            self._check_table_text(block)
            cursor = block.end + 2
        if cursor - 2 != len(self.text):
            msg = "Block spans do not cover the projection"
            raise ValueError(msg)
        return self

    def _check_table_text(self, block: ProjectedBlock) -> None:
        if not block.row_spans:
            return
        if self.text.count("\n", block.start, block.end) != len(block.row_spans) - 1 or any(
            self.text[row.end] != "\n" for row in block.row_spans[:-1]
        ):
            msg = "Row spans disagree with the projected table's line breaks"
            raise ValueError(msg)
        header = block.row_spans[0]
        columns = self.text.count("\t", header.start, header.end) + 1
        for span in block.row_spans:
            row = self.text[span.start : span.end]
            if (
                columns > MAX_COLS
                or row.count("\t") + 1 != columns
                or "\r" in row
                or not row.strip("\t")
            ):
                msg = "Projected table rows require rectangular TSV with a nonempty cell per row"
                raise ValueError(msg)


class HybridChunk(_ProjectionIdentity):
    """Bind rendered content, including repeated headers, to ordered exact source intervals."""

    text: str = Field(strict=True, min_length=1, max_length=MAX_PROJECTED_CHARS)
    heading_path: tuple[str, ...] = Field(max_length=6)
    block_types: tuple[BlockKind, ...] = Field(min_length=1, max_length=5)
    source_spans: tuple[TextSpan, ...] = Field(min_length=1)
    page_numbers: tuple[PageNumber, ...] = Field(min_length=1, max_length=MAX_PAGES)
    table_integrity: TableIntegrity
    token_estimate: int = Field(strict=True, ge=1)

    @model_validator(mode="after")
    def check_summary(self) -> Self:
        """Reject spans, costs or provenance summaries incompatible with the rendered text."""
        if sum(span.end - span.start for span in self.source_spans) != len(self.text):
            msg = "Source span lengths must equal the rendered character count"
            raise ValueError(msg)
        if any(a.end > b.start for a, b in pairwise(self.source_spans)):
            msg = "Chunk source spans must be ordered and disjoint"
            raise ValueError(msg)
        if self.token_estimate != len(self.text.encode("utf-8")):
            msg = "Token estimate must equal the rendered UTF-8 byte count"
            raise ValueError(msg)
        if tuple(sorted(set(self.page_numbers))) != self.page_numbers:
            msg = "Page numbers must be unique and sorted"
            raise ValueError(msg)
        if len(set(self.block_types)) != len(self.block_types) or (
            ("table" in self.block_types) and self.block_types != ("table",)
        ):
            msg = "Chunk block types must be distinct and tables must stand alone"
            raise ValueError(msg)
        if (self.table_integrity != "none") != (self.block_types == ("table",)):
            msg = "Only table chunks carry table integrity"
            raise ValueError(msg)
        return self
