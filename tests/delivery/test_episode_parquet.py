# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise numeric projection, declared budgets and page integrity with real Parquet."""

import importlib
import io
from typing import cast
from unittest.mock import Mock

import pytest

from datakeel.delivery import episode_parquet
from datakeel.delivery.episode_parquet import NumericReader


def _source(columns: dict[str, list[object]]) -> io.BytesIO:
    arrow = pytest.importorskip("pyarrow")
    parquet = importlib.import_module("pyarrow.parquet")
    out = io.BytesIO()
    parquet.write_table(
        arrow.table(columns),
        out,
        compression="NONE",
        write_statistics=False,
        use_dictionary=False,
        write_page_checksum=True,
    )
    out.seek(0)
    return out


def test_column_projection_skips_unused_payload_and_checks_selected_pages() -> None:
    """Damage in an unselected binary page does not affect the projected numeric scan."""
    marker = b"ignored binary payload"
    content = _source({"unused": [marker], "ordinal": [0x123456789ABCDEF]}).getvalue()
    reader = NumericReader()
    assert content.count(marker) == 1
    clean = io.BytesIO(content.replace(marker, marker.upper()))
    assert list(reader.rows(clean, ("ordinal",), 1)) == [(0x123456789ABCDEF,)]
    number = (0x123456789ABCDEF).to_bytes(8, "little")
    assert content.count(number) == 1
    corrupt = io.BytesIO(content.replace(number, bytes(8)))
    with pytest.raises(ValueError, match="Invalid LeRobot Parquet data"):
        list(reader.rows(corrupt, ("ordinal",), 1))


@pytest.mark.parametrize("limit", ["_MAX_FOOTER", "_MAX_GROUP", "_MAX_PROJECTED", "_MAX_BATCH"])
def test_numeric_reader_honors_each_budget_before_producing_valid_result(
    limit: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The footer, declared row-group, cumulative selected bytes and batch caps all apply."""
    source = _source({"index": list(range(20))})
    monkeypatch.setattr(episode_parquet, limit, 1)
    with pytest.raises(ValueError, match=r"oversized|budget|exceeds"):
        list(NumericReader().rows(source, ("index",), 20))


def test_refuse_chunks_exceeding_16_mib_projected_declaration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A selected group crossing its cap is rejected before iter_batches can decode it."""
    source = _source({"index": [10, 11, 12]})
    monkeypatch.setattr(episode_parquet, "MAX_DOCUMENT_BYTES", 1)
    with pytest.raises(ValueError, match="selected row-group"):
        list(NumericReader().rows(source, ("index",), 3))


def test_refuse_unsupported_projected_column_and_dataset_row_limit() -> None:
    """Only numeric coordinates or actions can cross the native adapter."""
    source = _source({"bad": ["1", "2"]})
    with pytest.raises(ValueError, match="row count"):
        list(NumericReader().rows(source, ("bad",), 1))
    with pytest.raises(ValueError, match="numeric"):
        list(NumericReader().rows(source, ("bad",), 2))


def test_action_counter_covers_missing_components_and_rows() -> None:
    """Count each partial or wholly absent action vector once, retaining valid zero actions."""
    values = cast("list[object]", [[0, 1], [None, 0], [], None])
    source = _source({"action": values})
    assert list(NumericReader().rows(source, ("action",), 4)) == [(0,), (1,), (1,), (1,)]


@pytest.mark.parametrize(
    ("values", "error"),
    [
        (-1, "invalid LeRobot Parquet column"),
        (1_000_000, "decoded batch"),
        (3_000_000, "selected row-group"),
    ],
)
def test_declared_leaf_values_are_charged_before_any_batch(
    values: int,
    error: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Compressed repeated numbers cannot hide allocation behind one variable action row."""
    source = _source({"action": [[0, 0]]})
    parquet = importlib.import_module("pyarrow.parquet")
    file = Mock()
    file.schema_arrow = parquet.ParquetFile(source).schema_arrow
    file.reader.column_paths = [["action", "list", "element"]]
    file.metadata.num_rows = file.metadata.num_row_groups = 1
    group = file.metadata.row_group.return_value
    group.num_rows = group.num_columns = 1
    group.total_byte_size = 50
    chunk = group.column.return_value
    chunk.total_uncompressed_size = chunk.total_compressed_size = 50
    chunk.file_path = ""
    chunk.num_values = values
    reader = NumericReader()
    monkeypatch.setattr(reader, "_factory", Mock(return_value=file))
    with pytest.raises(ValueError, match=error):
        list(reader.rows(source, ("action",), 1))
    file.iter_batches.assert_not_called()


def test_cumulative_preflight_counts_decoded_leaf_width(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Aggregate expansion is charged even when each projected group fits the batch ceiling."""
    arrow = pytest.importorskip("pyarrow")
    parquet = importlib.import_module("pyarrow.parquet")
    out = io.BytesIO()
    table = arrow.table({"action": [[1] * 100, [2] * 100]})
    parquet.write_table(table, out, row_group_size=1, use_dictionary=True)
    raw = out.getvalue()
    monkeypatch.setattr(episode_parquet, "_MAX_PROJECTED", 1500)
    with pytest.raises(ValueError, match="total projected Parquet budget"):
        list(NumericReader().rows(io.BytesIO(raw), ("action",), 2))
