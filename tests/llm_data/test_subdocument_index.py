# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise exhaustive grouped counts, collision resolution and scratch rollback."""

from __future__ import annotations

import hashlib
import io
from contextlib import closing
from typing import TYPE_CHECKING

import pytest

from datakeel.core.subdocument_models import SubdocumentLedgerRow, SubdocumentRequest
from datakeel.llm_data import subdocument_index
from datakeel.llm_data.subdocument_index import ScratchFull, SubdocumentIndex
from datakeel.llm_data.subdocument_units import Unit

if TYPE_CHECKING:
    from pathlib import Path

    from datakeel.llm_data.subdocument_units import UnitKind


def _unit(text: str, kind: UnitKind = "prose") -> Unit:
    return Unit(
        field="/text", start=0, end=len(text), kind=kind, normalized=text, status="eligible"
    )


def _add(index: SubdocumentIndex, line: int, unit: Unit, file_id: str = "a") -> None:
    index.add(unit, file_id, hashlib.sha256(file_id.encode()).hexdigest(), line, f"{line:064x}")


def test_forced_collisions_confirm_content_kind_and_canonical_witnesses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Inject collisions even between singletons, embedded NULs and different unit kinds."""
    monkeypatch.setattr(subdocument_index, "_unit_digest", lambda _: bytes(32))
    corpus = [
        _unit("reading\0voltage 41"),
        _unit("reading\0voltage 42"),
        _unit("reading\0voltage 41"),
        _unit("reading\0voltage 42"),
        _unit("reading\0voltage 42", "code"),
        _unit("reading"),
    ]
    expected = [[1, 3], [2, 4]]
    artifacts: list[bytes] = []
    for turn, order in enumerate(
        (list(enumerate(corpus, 1)), list(reversed(list(enumerate(corpus, 1)))))
    ):
        with closing(SubdocumentIndex(tmp_path / f"{turn}.sqlite", SubdocumentRequest())) as index:
            for number, unit in order:
                _add(index, number, unit)
            ledger = io.BytesIO()
            counts = index.summarize(ledger)
        assert (counts.indexed_units, counts.distinct_units, counts.duplicate_groups) == (6, 4, 2)
        assert [[w.line for w in group.witnesses] for group in counts.samples] == expected
        assert len({group.group_id for group in counts.samples}) == 2
        assert b"voltage" not in ledger.getvalue()
        assert counts.cross_source_pairs == 0
        artifacts.append(ledger.getvalue())
    assert artifacts[0] == artifacts[1]


def test_predecessor_and_sample_limits_do_not_change_global_counts(tmp_path: Path) -> None:
    """Many occurrences in the first file still witness the last file and count each pair once."""
    request = SubdocumentRequest(witness_limit=2)
    with closing(SubdocumentIndex(tmp_path / "index", request)) as index:
        for number in range(1, 81):
            _add(index, number, _unit("private shared value"))
        for number in range(1, 4):
            _add(index, number, _unit("private shared value"), "b")
        _add(index, 1, _unit("private shared value"), "c")
        ledger = io.BytesIO()
        counts = index.summarize(ledger)
    assert (counts.duplicate_occurrences, counts.cross_source_occurrences) == (84, 84)
    assert counts.cross_source_pairs == 80 * 3 + 80 + 3
    assert counts.duplicate_groups == counts.cross_source_groups == 1
    (sample,) = counts.samples
    assert sample.sources == 3
    assert [w.file_id for w in sample.witnesses] == ["a", "b"]
    entries = [
        SubdocumentLedgerRow.model_validate_json(row) for row in ledger.getvalue().splitlines()
    ]
    assert len(entries) == counts.ledger_rows == 84
    assert (entries[-1].witness.file_id, entries[-1].witness.line) == ("c", 1)
    assert counts.ledger_sha256 == hashlib.sha256(ledger.getvalue()).hexdigest()
    assert "private" not in counts.model_dump_json()


def test_zero_samples_and_witness_limit_preserve_ledger_bytes(tmp_path: Path) -> None:
    """Both presentation budgets are independent of exhaustive measurements."""
    reports = []
    for number, request in enumerate(
        (SubdocumentRequest(group_sample_limit=0), SubdocumentRequest(witness_limit=0))
    ):
        with closing(SubdocumentIndex(tmp_path / str(number), request)) as index:
            for line in range(1, 4):
                _add(index, line, _unit("shared"))
            reports.append(index.summarize(io.BytesIO()))
    assert not reports[0].samples
    assert reports[1].samples[0].witnesses == ()
    assert reports[0].ledger_sha256 == reports[1].ledger_sha256
    assert reports[0].duplicate_occurrences == reports[1].duplicate_occurrences == 3


def test_sqlite_full_rolls_back_one_occurrence_no_phantom_groups(tmp_path: Path) -> None:
    """Allocations that hit the hard page limit preserve every previously committed unit."""
    request = SubdocumentRequest(max_scratch_bytes=3 * 4096, scratch_cache_kib=64)
    with closing(SubdocumentIndex(tmp_path / "index", request)) as index:
        _add(index, 1, _unit("shared"))
        _add(index, 2, _unit("shared"))
        committed = 2
        for line in range(3, 1000):
            try:
                _add(index, line, _unit(f"unique-{line}"))
            except ScratchFull:
                break
            committed += 1
        else:
            pytest.fail("SQLite accepted more occurrences than the page budget permits")
        counts = index.summarize(io.BytesIO())
        assert 0 < index.size_bytes() <= request.max_scratch_bytes
    assert counts.indexed_units == committed
    assert counts.distinct_units == committed - 1
    assert counts.duplicate_occurrences == counts.ledger_rows == 2


def test_impossible_schema_budget_keeps_empty_index(tmp_path: Path) -> None:
    """The disk budget applies to SQLite's own metadata before any records are created."""
    with closing(
        SubdocumentIndex(tmp_path / "index", SubdocumentRequest(max_scratch_bytes=1))
    ) as index:
        with pytest.raises(ScratchFull):
            _add(index, 1, _unit("sample"))
        assert index.size_bytes() == index.summarize(io.BytesIO()).indexed_units == 0


def test_preview_masks_text_and_digits_before_export(tmp_path: Path) -> None:
    """Show layout and number positions without exporting source text or numeric values."""
    text = "私用 😀\t012\n" + "secret" * 12
    with closing(SubdocumentIndex(tmp_path / "index", SubdocumentRequest())) as index:
        for number in (1, 2):
            _add(index, number, _unit(text, kind="code"))
        sample = index.summarize(io.BytesIO()).samples[0]
    assert sample.preview == "•• •\t###\n" + "•" * 39 + "…"
    assert len(sample.preview) == 49
