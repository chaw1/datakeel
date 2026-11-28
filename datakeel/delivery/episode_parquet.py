# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Bound and project only numeric coordinates and action presence from local Parquet."""

from __future__ import annotations

import importlib
import inspect
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, cast

from datakeel.core.episode_models import MAX_DOCUMENT_BYTES
from datakeel.core.errors import ValidationError

if TYPE_CHECKING:
    from collections.abc import Iterator
    from typing import BinaryIO

MAX_FRAMES = 5_000_000
_ENVELOPE_BYTES = 12
_MAX_FOOTER = 2**20
_MAX_GROUP = 128 * 2**20
_MAX_PROJECTED = 256 * 2**20
_MAX_BATCH = 2**20
_BATCH_ROWS = 256
_MAX_LEAVES = 2048
_MAX_GROUPS = 4096
_NUMBERS = frozenset(
    {"float", "double"}
    | {f"{prefix}{bits}" for prefix in ("int", "uint") for bits in (8, 16, 32, 64)}
)


class _Field(Protocol):
    type: object


class _Schema(Protocol):
    names: list[str]

    def field(self, name: str) -> _Field: ...


class _Chunk(Protocol):
    num_values: int
    file_path: str
    total_uncompressed_size: int
    total_compressed_size: int


class _Group(Protocol):
    num_rows: int
    total_byte_size: int
    num_columns: int

    def column(self, index: int) -> _Chunk: ...


class _Meta(Protocol):
    num_rows: int
    num_row_groups: int

    def row_group(self, index: int) -> _Group: ...


class _Reader(Protocol):
    column_paths: list[list[str]]


class _Array(Protocol):
    def to_pylist(self) -> list[object]: ...


class _Batch(Protocol):
    nbytes: int
    num_rows: int
    schema: _Schema

    def column(self, index: int) -> _Array: ...


class _File(Protocol):
    schema_arrow: _Schema
    metadata: _Meta
    reader: _Reader

    def iter_batches(
        self, *, columns: list[str], use_threads: bool, batch_size: int, row_groups: list[int]
    ) -> Iterator[_Batch]: ...


class _Factory(Protocol):
    def __call__(
        self,
        stream: BinaryIO,
        /,
        *,
        pre_buffer: bool,
        page_checksum_verification: bool,
        thrift_string_size_limit: int,
        thrift_container_size_limit: int,
        arrow_extensions_enabled: bool,
    ) -> _File: ...


def _footer(stream: BinaryIO) -> None:
    size = stream.seek(0, 2)
    if size < _ENVELOPE_BYTES:
        msg = "Truncated LeRobot Parquet footer"
        raise ValidationError(msg)
    stream.seek(-8, 2)
    footer, magic = stream.read(4), stream.read(4)
    if magic != b"PAR1" or not 0 < int.from_bytes(footer, "little") <= min(
        _MAX_FOOTER, size - _ENVELOPE_BYTES
    ):
        msg = "Invalid or oversized LeRobot Parquet footer (limit 1 MiB)"
        raise ValidationError(msg)
    stream.seek(0)


@dataclass(frozen=True)
class _Shape:
    nested: bool
    items_per_row: int | None


def _shape(file: _File, name: str) -> _Shape:
    dtype = file.schema_arrow.field(name).type
    kind = str(dtype)
    nested = name == "action" and kind.startswith(("list<", "fixed_size_list<", "large_list<"))
    if nested:
        kind = str(getattr(dtype, "value_type", ""))
    if kind not in _NUMBERS:
        msg = f"LeRobot column {name} must have numeric values"
        raise ValidationError(msg)
    if not nested:
        return _Shape(nested=False, items_per_row=1)
    width: object = getattr(dtype, "list_size", None)
    return _Shape(nested=True, items_per_row=width if isinstance(width, int) else None)


def _columns(file: _File, names: tuple[str, ...]) -> dict[int, _Shape]:
    schema = file.schema_arrow
    if len(set(schema.names)) != len(schema.names) or not set(names).issubset(schema.names):
        msg = "Missing or duplicate required LeRobot Parquet columns"
        raise ValidationError(msg)
    shapes = {name: _shape(file, name) for name in names}
    paths = file.reader.column_paths
    if not 0 < len(paths) <= _MAX_LEAVES or any(
        any(".".join(path[:i]) in names for i in range(2, len(path) + 1)) for path in paths
    ):
        msg = "Oversized or ambiguous nested LeRobot Parquet schema"
        raise ValidationError(msg)
    return {i: shapes[path[0]] for i, path in enumerate(paths) if path[0] in shapes}


def _decoded_bound(shape: _Shape, rows: int, values: int) -> int:
    # Allow 8-byte numeric values/offsets and both child and parent validity bitmaps.
    result = 8 * values + (values + 7) // 8
    if shape.nested:
        result += 8 * (rows + 1) + (rows + 7) // 8
    return result


def _group_bytes(group: _Group, selected: dict[int, _Shape]) -> int:
    if not 0 < group.total_byte_size <= _MAX_GROUP or not 0 < group.num_columns <= _MAX_LEAVES:
        msg = "LeRobot Parquet row-group exceeds declared size budget"
        raise ValidationError(msg)
    rows = group.num_rows
    batch_rows = min(rows, _BATCH_ROWS)
    projected = batch = 0
    for index in range(group.num_columns):
        chunk = group.column(index)
        values = chunk.num_values
        if (
            chunk.file_path
            or min(values, chunk.total_compressed_size, chunk.total_uncompressed_size) < 0
        ):
            msg = "External or invalid LeRobot Parquet column chunk"
            raise ValidationError(msg)
        if index not in selected:
            continue
        shape = selected[index]
        # Variable-length lists may concentrate every leaf value into just one row.
        if shape.items_per_row is None:
            batch_values = values
        else:
            values = max(values, rows * shape.items_per_row)
            batch_values = batch_rows * shape.items_per_row
        decoded = _decoded_bound(shape, rows, values)
        projected += max(chunk.total_uncompressed_size, chunk.total_compressed_size, decoded)
        batch += _decoded_bound(shape, batch_rows, batch_values)
    if projected > MAX_DOCUMENT_BYTES:
        msg = "LeRobot Parquet selected row-group chunks exceed 16 MiB"
        raise ValidationError(msg)
    if batch > _MAX_BATCH:
        msg = "LeRobot Parquet decoded batch may exceed 1 MiB budget"
        raise ValidationError(msg)
    return projected


def _declared_bytes(file: _File, selected: dict[int, _Shape]) -> int:
    meta = file.metadata
    if not 0 < meta.num_row_groups <= _MAX_GROUPS:
        msg = "LeRobot Parquet row-group count outside budget"
        raise ValidationError(msg)
    total = rows = 0
    for index in range(meta.num_row_groups):
        group = meta.row_group(index)
        if not 0 < group.num_rows <= meta.num_rows - rows:
            msg = "Inconsistent LeRobot Parquet row-group row count"
            raise ValidationError(msg)
        rows += group.num_rows
        total += _group_bytes(group, selected)
    if rows != meta.num_rows:
        msg = "LeRobot row-group totals disagree with the file footer"
        raise ValidationError(msg)
    return total


def _batches(file: _File, names: tuple[str, ...]) -> Iterator[_Batch]:
    # Keep each batch inside the group for which its allocation bound was proven.
    for group in range(file.metadata.num_row_groups):
        yield from file.iter_batches(
            columns=list(names), use_threads=False, batch_size=_BATCH_ROWS, row_groups=[group]
        )


def _value(name: str, value: object) -> int | float:
    if name == "action":
        items = cast("list[object]", value) if isinstance(value, list) else [value]
        return int(
            not items
            or any(not isinstance(item, int | float) or not math.isfinite(item) for item in items)
        )
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        msg = f"Invalid or missing numeric LeRobot value in {name}"
        raise ValidationError(msg)
    return value


def _batch_values(batch: _Batch, names: tuple[str, ...]) -> Iterator[tuple[int | float, ...]]:
    if batch.nbytes > _MAX_BATCH or set(batch.schema.names) != set(names):
        msg = "Unexpected or oversized LeRobot Parquet projection"
        raise ValidationError(msg)
    columns = [batch.column(batch.schema.names.index(name)).to_pylist() for name in names]
    for row in zip(*columns, strict=True):
        yield tuple(_value(name, item) for name, item in zip(names, row, strict=True))


class NumericReader:
    """Read a dataset's projections under shared declared-byte and decoded-byte budgets."""

    def __init__(self) -> None:
        """Load the user-installed reader only for the native numeric profile."""
        try:
            module = importlib.import_module("pyarrow.parquet")
            self._factory = cast("_Factory", module.ParquetFile)
            self._error = cast("type[Exception]", importlib.import_module("pyarrow").ArrowException)
        except ImportError as exc:
            msg = "Native LeRobot Parquet requires PyArrow. Run: python -m pip install pyarrow"
            raise ValidationError(msg) from exc
        if "arrow_extensions_enabled" not in inspect.signature(self._factory).parameters:
            msg = "Native LeRobot needs a newer PyArrow. Run: python -m pip install -U pyarrow"
            raise ValidationError(msg)
        self._declared = _MAX_PROJECTED
        self._decoded = _MAX_PROJECTED

    def rows(
        self, stream: BinaryIO, names: tuple[str, ...], row_limit: int
    ) -> Iterator[tuple[int | float, ...]]:
        """Check footer and groups before iterating exact projected columns in bounded batches."""
        _footer(stream)
        try:
            file = self._factory(
                stream,
                pre_buffer=False,
                page_checksum_verification=True,
                thrift_string_size_limit=_MAX_FOOTER,
                thrift_container_size_limit=65_536,
                arrow_extensions_enabled=False,
            )
            count = file.metadata.num_rows
            if not 0 < count <= row_limit:
                msg = "LeRobot Parquet row count outside remaining budget"
                raise ValidationError(msg)
            self._declared -= _declared_bytes(file, _columns(file, names))
            if self._declared < 0:
                msg = "LeRobot total projected Parquet budget exceeded"
                raise ValidationError(msg)
            seen = 0
            for batch in _batches(file, names):
                seen += batch.num_rows
                self._decoded -= batch.nbytes
                if seen > count or self._decoded < 0:
                    msg = "Exceeded LeRobot Parquet decoded budget or declared count"
                    raise ValidationError(msg)
                yield from _batch_values(batch, names)
            if seen != count:
                msg = "LeRobot Parquet row count disagrees with metadata"
                raise ValidationError(msg)
        except (self._error, OSError) as exc:
            msg = f"Invalid LeRobot Parquet data ({type(exc).__name__})"
            raise ValidationError(msg) from exc
