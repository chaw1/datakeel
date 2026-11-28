# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise the optional Arrow reader boundary using projected, sliced record batches."""

from __future__ import annotations

import struct
from contextlib import nullcontext
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import TYPE_CHECKING, NamedTuple

import pytest

from datakeel.delivery import audit_parquet
from datakeel.delivery.audit import audit_dataset
from datakeel.delivery.audit_models import AuditRecord, AuditRequest, ParquetAuditOptions

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path
    from typing import BinaryIO

    from datakeel.persistence import Database


class Field(NamedTuple):
    """Describe a top-level field without importing Arrow."""

    name: str
    type: str


@dataclass
class Schema:
    """Compare the order, names and types of every declared field."""

    fields: tuple[Field, ...]

    @property
    def names(self) -> list[str]:
        """Return Arrow's ordered field names."""
        return [column.name for column in self.fields]

    def field(self, name: str) -> Field:
        """Look up a top-level field."""
        return self.fields[self.names.index(name)]

    def equals(self, other: Schema) -> bool:
        """Compare full schemas, including fields omitted from projection."""
        return self.fields == other.fields


@dataclass
class Column:
    """Expose the offset buffer separately from conversion to Python strings."""

    values: list[str | None]
    type: str
    decoded: bool = False
    offset: int = 1  # Simulate an Arrow slice starting after an unselected 5-byte value.

    def buffers(self) -> tuple[None, bytes, bytes]:
        """Return native string offsets, including repeated offsets for nulls."""
        offsets = [0, 5]
        for value in self.values:
            offsets.append(offsets[-1] + len((value or "").encode()))
        code = "q" if self.type == "large_string" else "i"
        return None, struct.pack(f"<{len(offsets)}{code}", *offsets), bytes(offsets[-1])

    def to_pylist(self) -> list[str | None]:
        """Record Python materialization independently of Arrow buffer inspection."""
        self.decoded = True
        return self.values


@dataclass
class Batch:
    """Return only the arrays projected by the caller."""

    schema: Schema
    columns: list[Column]

    @property
    def num_rows(self) -> int:
        """Mirror the record batch row count."""
        return len(self.columns[0].values)

    def column(self, index: int) -> Column:
        """Read a projected column by position."""
        return self.columns[index]


@dataclass
class Shard:
    """Simulate footer row counts, physical field order and on-demand page reads."""

    schema_arrow: Schema
    rows: list[dict[str, str | None]]
    footer_rows: int | None = None
    requested: list[tuple[tuple[str, ...], int]] = field(default_factory=list)
    batches: list[Batch] = field(default_factory=list)

    @property
    def metadata(self) -> SimpleNamespace:
        """A large claimed row count needs no fabricated payload or allocations."""
        return SimpleNamespace(
            num_rows=len(self.rows) if self.footer_rows is None else self.footer_rows,
            num_row_groups=0,
        )

    def iter_batches(
        self, *, batch_size: int, columns: list[str], use_threads: bool
    ) -> Iterator[Batch]:
        """Require bounded, projected reads and create each batch only as consumed."""
        assert 0 < batch_size < 10_000
        self.requested.append((tuple(columns), batch_size))
        schema = Schema(tuple(self.schema_arrow.field(name) for name in columns))
        for start in range(0, len(self.rows), batch_size):
            rows = self.rows[start : start + batch_size]
            arrays = [Column([row[col.name] for row in rows], col.type) for col in schema.fields]
            batch = Batch(schema, arrays)
            self.batches.append(batch)
            yield batch


@dataclass
class LocalReader:
    """Associate local file contents with a reader double and check file lifetime."""

    root: Path
    files: dict[str, Shard] = field(default_factory=dict)
    streams: list[BinaryIO] = field(default_factory=list)

    def add(self, name: str, shard: Shard) -> None:
        """Write a generated descriptor-readable file, without encoding Arrow bytes."""
        (self.root / name).write_bytes(name.encode())
        self.files[name] = shard

    def open(self, stream: BinaryIO) -> nullcontext[Shard]:
        """Accept the existing local fd, without taking a path for another open."""
        self.streams.append(stream)
        return nullcontext(self.files[stream.read().decode()])

    def records(self, **options: object) -> list[tuple[str, int, AuditRecord]]:
        """Collect the reader iterator for checks on deterministic boundaries."""
        return list(
            audit_parquet.iter_parquet_records(
                self.root, tuple(self.files), ParquetAuditOptions.model_validate(options)
            )
        )


@pytest.fixture
def reader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> LocalReader:
    """Install the local fake so the contracts run in both base and optional environments."""
    local = LocalReader(tmp_path)
    monkeypatch.setattr(audit_parquet, "_load_reader", lambda: local.open)
    return local


def test_renamed_projection_omits_media_and_preserves_shard_coordinates(
    reader: LocalReader,
) -> None:
    """An explicit text mapping leaves binary and nested media columns untouched."""
    schema = Schema(
        (
            Field("path", "binary"),
            Field("body", "large_string"),
            Field("group", "null"),
            Field("picture", "struct<pixels: binary>"),
            Field("fold", "string"),
            Field("label", "string"),
        )
    )
    second = Shard(schema, [{"body": "β", "fold": "test", "label": None, "group": None}])
    first = Shard(schema, [{"body": "猫", "fold": "train", "label": "图", "group": None}])
    reader.add("z.parquet", second)
    reader.add("a.parquet", first)
    assert reader.records(text_column="body", split_column="fold") == [
        ("a.parquet", 1, AuditRecord(text="猫", split="train", label="图")),
        ("z.parquet", 1, AuditRecord(text="β", split="test")),
    ]
    for shard in (first, second):
        assert len(shard.requested) == 1
        assert set(shard.requested[0][0]) == {"body", "fold", "label", "group"}
    assert all(stream.closed for stream in reader.streams)


def test_default_limit_skips_page_decode_on_oversized_footer(reader: LocalReader) -> None:
    """A million-row footer rejects the complete input before its first page is requested."""
    shard = Shard(Schema((Field("text", "string"),)), [], footer_rows=1_000_000)
    reader.add("many.parquet", shard)
    with pytest.raises(ValueError, match=r"(?i)record|row"):
        reader.records()
    assert not shard.requested
    assert all(stream.closed for stream in reader.streams)


def test_record_limit_spans_shards_and_includes_equality(reader: LocalReader) -> None:
    """Each shard alone fits, and the exact combined count is accepted."""
    schema = Schema((Field("text", "string"),))
    for name in ("a.parquet", "b.parquet"):
        reader.add(name, Shard(schema, [{"text": "one"}, {"text": "two"}]))
    with pytest.raises(ValueError, match=r"(?i)record|row"):
        reader.records(max_records=3)
    assert [index for _, index, _ in reader.records(max_records=4)] == [1, 2, 1, 2]


def test_under_limit_stream_consumes_all_batches(reader: LocalReader) -> None:
    """A legal multi-batch input retains its tail and its original row coordinates."""
    rows = [{"text": str(index)} for index in range(1, 2_001)]
    shard = Shard(Schema((Field("text", "string"),)), rows)
    reader.add("records.parquet", shard)
    records = reader.records(max_records=len(rows))
    assert [row.text for _, _, row in records] == [row["text"] for row in rows]
    assert [ordinal for _, ordinal, _ in records] == list(range(1, 2_001))
    assert len(shard.batches) > 1


def test_decoded_budget_counts_all_mapped_utf8_values_before_python_conversion(
    reader: LocalReader,
) -> None:
    """Offsets exclude slice prefixes and nulls, and charge text, split, group and label."""
    schema = Schema(
        (
            Field("text", "large_string"),
            Field("split", "string"),
            Field("label", "string"),
            Field("group", "string"),
        )
    )
    first = Shard(schema, [{"text": "猫", "split": "train", "label": "A", "group": None}])
    second = Shard(schema, [{"text": "猫", "split": "val", "label": None, "group": "犬"}])
    reader.add("1.parquet", first)
    reader.add("2.parquet", second)
    with pytest.raises(ValueError, match=r"(?i)byte|payload"):
        reader.records(max_decoded_bytes=17)
    assert second.batches
    assert not any(column.decoded for column in second.batches[-1].columns)
    assert len(reader.records(max_decoded_bytes=18)) == 2


@pytest.mark.parametrize(
    ("fields", "options"),
    [
        ((Field("other", "string"),), {}),
        ((Field("text", "string"), Field("path", "string")), {}),
        ((Field("text", "string"), Field("text", "string")), {}),
        ((Field("text", "binary"),), {}),
        ((Field("text", "list<string>"),), {}),
        ((Field("text", "string"), Field("split", "int64")), {}),
        ((Field("text", "string"),), {"label_column": "missing"}),
        ((Field("text", "string"),), {"text_column": "absent"}),
        ((Field("split", "string"),), {"text_column": "split"}),
    ],
)
def test_invalid_mapping_or_schema_fails_before_batch_read(
    reader: LocalReader, fields: tuple[Field, ...], options: dict[str, object]
) -> None:
    """An invalid mapping or unsupported field type cannot trigger a decode."""
    shard = Shard(Schema(fields), [])
    reader.add("invalid.parquet", shard)
    with pytest.raises(ValueError, match=r"(?i)column|field|mapping|schema|content"):
        reader.records(**options)
    assert not shard.requested


def test_unselected_field_type_change_rejects_shard(reader: LocalReader) -> None:
    """A structural change in an unselected field invalidates the shard set."""
    for name, content_type in (("a.parquet", "binary"), ("b.parquet", "int64")):
        schema = Schema((Field("text", "string"), Field("payload", content_type)))
        reader.add(name, Shard(schema, [{"text": "record"}]))
    with pytest.raises(ValueError, match=r"(?i)schema"):
        reader.records()
    assert not reader.files["b.parquet"].requested


@pytest.mark.parametrize(
    ("row", "error"),
    [
        ({"text": None, "split": "train"}, "text|content|null"),
        ({"text": "row", "split": "dev"}, "split|row"),
    ],
)
def test_invalid_values_rejected(
    reader: LocalReader, row: dict[str, str | None], error: str
) -> None:
    """Split membership and presence of the selected content value are required."""
    shard = Shard(Schema((Field("text", "string"), Field("split", "string"))), [row])
    reader.add("bad-row.parquet", shard)
    with pytest.raises(ValueError, match="(?i)" + error):
        reader.records()


def test_global_budget_counts_path_values(reader: LocalReader) -> None:
    """Path references consume their UTF-8 byte length in the projected row."""
    path = "猫.png"
    shard = Shard(Schema((Field("path", "string"),)), [{"path": path}])
    reader.add("paths.parquet", shard)
    with pytest.raises(ValueError, match=r"(?i)byte|payload"):
        reader.records(max_decoded_bytes=len(path.encode()) - 1)
    assert reader.records(max_decoded_bytes=len(path.encode()))[0][2].path == path


@pytest.mark.parametrize("footer_rows", [1, 3])
def test_corrupt_footer_row_count_rejected(reader: LocalReader, footer_rows: int) -> None:
    """A footer count inconsistent with the decoded stream cannot establish completeness."""
    shard = Shard(Schema((Field("text", "string"),)), [{"text": "a"}, {"text": "b"}], footer_rows)
    reader.add("truncated.parquet", shard)
    with pytest.raises(ValueError, match=r"(?i)record|row|count|footer"):
        reader.records()


def test_truncated_batch_releases_source(
    reader: LocalReader, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A late failure reading a second page closes the descriptor and aborts the generator."""
    shard = Shard(Schema((Field("text", "string"),)), [{"text": "first"}])
    original = shard.iter_batches

    def broken_batches(**kwargs: object) -> Iterator[Batch]:
        yield from original(**kwargs)
        message = "truncated page"
        raise OSError(message)

    monkeypatch.setattr(shard, "iter_batches", broken_batches)
    reader.add("incomplete.parquet", shard)
    with pytest.raises((ValueError, OSError)):
        reader.records()
    assert all(stream.closed for stream in reader.streams)


def test_dotted_mapping_cannot_select_unmapped_nested_leaf(reader: LocalReader) -> None:
    """A literal dotted field must not also request pixels under a same-named struct prefix."""
    schema = Schema((Field("photo.body", "string"), Field("photo", "struct<body: binary>")))
    shard = Shard(schema, [])
    shard.reader = SimpleNamespace(column_paths=[["photo.body"], ["photo", "body"]])
    reader.add("dotted.parquet", shard)
    with pytest.raises(ValueError, match=r"(?i)ambiguous|nested"):
        reader.records(text_column="photo.body")
    assert not shard.requested


def test_external_chunk_footer_fails_before_decoding(
    reader: LocalReader, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject Parquet metadata that delegates bytes to a second file or URI."""
    shard = Shard(Schema((Field("text", "string"),)), [])
    group = SimpleNamespace(
        num_columns=1, column=lambda _: SimpleNamespace(file_path="unused.parquet")
    )
    metadata = SimpleNamespace(num_rows=0, num_row_groups=1, row_group=lambda _: group)
    monkeypatch.setattr(Shard, "metadata", metadata)
    reader.add("external.parquet", shard)
    with pytest.raises(ValueError, match=r"(?i)external"):
        reader.records()
    assert not shard.requested


def test_projected_rows_reach_native_audit_and_leakage_gate(
    reader: LocalReader, db: Database
) -> None:
    """Exercise the audit-to-reader wiring in the base installation with isolated native QA."""
    name = "train-test.parquet"
    schema = Schema((Field("body", "string"), Field("fold", "string")))
    rows = [{"body": "Shared training text.", "fold": split} for split in ("train", "test")]
    reader.add(name, Shard(schema, rows))
    workspace = reader.root / "samples"
    workspace.mkdir()
    request = AuditRequest(
        path=reader.root / name,
        format="parquet",
        fail_on_leakage=True,
        parquet=ParquetAuditOptions(text_column="body", split_column="fold"),
    )

    result = audit_dataset(db, request, workspace)

    assert result.format == "parquet"
    assert result.quality.file_count == 2
    assert result.splits == {"train": 1, "test": 1}
    assert {pair.kind for pair in result.leakage.pairs} == {"exact"}
    assert result.gate_failures == ("cross_split_leakage",)


def test_staging_error_closes_suspended_reader(reader: LocalReader, db: Database) -> None:
    """A path error in the consumer must close the shard even if its exception is retained."""
    name = "references.parquet"
    reader.add(name, Shard(Schema((Field("path", "string"),)), [{"path": "../outside.png"}]))
    request = AuditRequest(path=reader.root / name, format="parquet")
    with pytest.raises(ValueError, match="inside the audit root") as failure:
        audit_dataset(db, request, reader.root)
    assert failure.traceback
    assert len(reader.streams) == 1
    assert reader.streams[0].closed
