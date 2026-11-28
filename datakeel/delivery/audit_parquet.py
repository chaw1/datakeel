# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Read projected local Parquet batches under a dataset-wide row and UTF-8 payload budget."""

from __future__ import annotations

import importlib
import inspect
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, cast

from pydantic import ValidationError as ModelValidationError

from datakeel.core.errors import ValidationError
from datakeel.delivery.audit_models import AuditRecord
from datakeel.delivery.audit_paths import open_source

if TYPE_CHECKING:
    from collections.abc import Buffer, Callable, Generator, Iterator, Sequence
    from contextlib import AbstractContextManager
    from pathlib import Path
    from typing import BinaryIO

    from datakeel.delivery.audit_models import ParquetAuditOptions

_BATCH_ROWS = 256


class _Field(Protocol):
    type: object


class _Schema(Protocol):
    names: list[str]

    def field(self, name: str) -> _Field: ...
    def equals(self, other: _Schema) -> bool: ...


class _Array(Protocol):
    offset: int

    def buffers(self) -> Sequence[Buffer | None]: ...
    def to_pylist(self) -> list[object]: ...


class _Batch(Protocol):
    schema: _Schema
    num_rows: int

    def column(self, index: int) -> _Array: ...


class _Chunk(Protocol):
    file_path: str


class _RowGroup(Protocol):
    num_columns: int

    def column(self, index: int) -> _Chunk: ...


class _Metadata(Protocol):
    num_rows: int
    num_row_groups: int

    def row_group(self, index: int) -> _RowGroup: ...


class _LeafPaths(Protocol):
    column_paths: list[list[str]]


class _File(Protocol):
    schema_arrow: _Schema
    metadata: _Metadata
    reader: _LeafPaths

    def iter_batches(
        self, *, batch_size: int, columns: list[str], use_threads: bool
    ) -> Iterator[_Batch]: ...


class _Factory(Protocol):
    def __call__(
        self, source: BinaryIO, /, *, pre_buffer: bool, page_checksum_verification: bool
    ) -> _File: ...


def _load_reader() -> Callable[[BinaryIO], AbstractContextManager[_File]]:
    try:
        factory = cast("_Factory", importlib.import_module("pyarrow.parquet").ParquetFile)
        arrow_error = cast("type[Exception]", importlib.import_module("pyarrow").ArrowException)
    except ImportError as exc:
        message = "Parquet audit requires PyArrow. Install it with: pip install pyarrow"
        raise ValidationError(message) from exc
    if "page_checksum_verification" not in inspect.signature(factory).parameters:
        message = "Parquet audit needs PyArrow with page checksums. Run: pip install -U pyarrow"
        raise ValidationError(message)

    @contextmanager
    def checked(source: BinaryIO) -> Generator[_File]:
        try:
            # Disable range coalescing/read-ahead across the projected column chunks.
            yield factory(source, pre_buffer=False, page_checksum_verification=True)
        except arrow_error as exc:
            message = f"Invalid or unreadable Parquet data ({type(exc).__name__})"
            raise ValidationError(message) from exc

    return checked


@dataclass(frozen=True)
class _Column:
    role: str
    name: str
    kind: str


def _content(schema: _Schema, options: ParquetAuditOptions) -> dict[str, str]:
    candidates = {
        role: name
        for role, name in (("text", options.text_column), ("path", options.path_column))
        if name is not None
    }
    candidates = candidates or {role: role for role in ("text", "path") if role in schema.names}
    if len(candidates) != 1:
        message = "Parquet requires exactly one text or path column; map the content explicitly"
        raise ValidationError(message)
    return candidates


def _check_dotted_names(shard: _File, names: set[str]) -> None:
    # Arrow selects leaves by dotted prefix. A literal top-level "a.b" can also
    # match the leaves of a separate struct "a" even when schema names are unique.
    dotted = {name for name in names if "." in name}
    if dotted:
        for path in shard.reader.column_paths:
            if any(".".join(path[:i]) in dotted for i in range(2, len(path) + 1)):
                message = "Ambiguous dotted Parquet column matches a nested field"
                raise ValidationError(message)


def _projection(shard: _File, options: ParquetAuditOptions) -> tuple[_Column, ...]:
    schema = shard.schema_arrow
    if len(set(schema.names)) != len(schema.names):
        message = "Parquet schema contains duplicate column names"
        raise ValidationError(message)
    mapping = _content(schema, options)
    for role, name in (
        ("split", options.split_column),
        ("label", options.label_column),
        ("group", options.group_column),
    ):
        if name is not None or role in schema.names:
            mapping[role] = role if name is None else name
    names = set(mapping.values())
    if len(names) != len(mapping) or not names.issubset(schema.names):
        message = "Mapped Parquet columns must exist and identify distinct source columns"
        raise ValidationError(message)
    _check_dotted_names(shard, names)
    columns = tuple(
        _Column(role, name, str(schema.field(name).type)) for role, name in mapping.items()
    )
    for column in columns:
        if column.kind not in {"string", "large_string"} and not (
            column.kind == "null" and column.role not in {"path", "text"}
        ):
            message = f"Parquet {column.role} column must contain scalar UTF-8 strings"
            raise ValidationError(message)
    return columns


def _payload_bytes(array: _Array, kind: str, rows: int) -> int:
    if kind == "null" or not rows:
        return 0
    offsets = array.buffers()[1]
    if offsets is None:
        message = "Invalid Parquet string array without offsets"
        raise ValidationError(message)
    # The span respects sliced arrays. Inspecting the offsets avoids copying a
    # potentially over-budget decoded string into Python just to measure it.
    positions = memoryview(offsets).cast("i" if kind == "string" else "q")
    return positions[array.offset + rows] - positions[array.offset]


@dataclass
class _Budget:
    rows_left: int
    bytes_left: int

    def check_rows(self, rows: int) -> None:
        if rows < 0 or rows > self.rows_left:
            message = "Parquet input exceeds the record limit (--max-records)"
            raise ValidationError(message)


def _batch_records(
    batch: _Batch, columns: tuple[_Column, ...], budget: _Budget
) -> Iterator[AuditRecord]:
    budget.check_rows(batch.num_rows)
    budget.rows_left -= batch.num_rows
    names = batch.schema.names
    if len(names) != len(columns) or set(names) != {col.name for col in columns}:
        message = "Parquet reader returned unexpected projected columns"
        raise ValidationError(message)
    arrays = [batch.column(names.index(col.name)) for col in columns]
    budget.bytes_left -= sum(
        _payload_bytes(array, col.kind, batch.num_rows)
        for col, array in zip(columns, arrays, strict=True)
    )
    if budget.bytes_left < 0:
        message = "Parquet input exceeds the decoded UTF-8 payload limit (--max-decoded-bytes)"
        raise ValidationError(message)
    roles = [col.role for col in columns]
    for row in zip(*(array.to_pylist() for array in arrays), strict=True):
        if row[0] is None:
            message = "Parquet content (text or path) must not be null"
            raise ValidationError(message)
        try:
            record = AuditRecord.model_validate(dict(zip(roles, row, strict=True)), strict=True)
        except ModelValidationError as exc:
            field = exc.errors(include_input=False)[0]["loc"][0]
            message = f"Invalid Parquet record field: {field}"
            raise ValidationError(message) from exc
        yield record


def _check_embedded_chunks(metadata: _Metadata) -> None:
    for index in range(metadata.num_row_groups):
        group = metadata.row_group(index)
        if any(group.column(i).file_path for i in range(group.num_columns)):
            message = (
                "Parquet shards must contain their own data (external column chunks are invalid)"
            )
            raise ValidationError(message)


def iter_parquet_records(
    root: Path, manifests: tuple[str, ...], options: ParquetAuditOptions
) -> Generator[tuple[str, int, AuditRecord]]:
    """Yield verified records with shard-relative identities in deterministic source order."""
    if not manifests:
        message = "Expected a local .parquet file or a directory of Parquet shards"
        raise ValidationError(message)
    reader = _load_reader()
    budget = _Budget(options.max_records, options.max_decoded_bytes)
    schema: _Schema | None = None
    for manifest in sorted(manifests):
        with open_source(root, manifest) as stream, reader(stream) as shard:
            if schema is not None and not schema.equals(shard.schema_arrow):
                message = "Inconsistent Parquet shard schemas"
                raise ValidationError(message)
            schema = shard.schema_arrow
            budget.check_rows(shard.metadata.num_rows)
            _check_embedded_chunks(shard.metadata)
            columns = _projection(shard, options)
            batches = shard.iter_batches(
                batch_size=min(_BATCH_ROWS, options.max_records),
                columns=[col.name for col in columns],
                use_threads=False,
            )
            index = 0
            for batch in batches:
                for record in _batch_records(batch, columns, budget):
                    index += 1
                    yield manifest, index, record
            if index != shard.metadata.num_rows:
                message = "Parquet row count disagrees with shard metadata"
                raise ValidationError(message)
