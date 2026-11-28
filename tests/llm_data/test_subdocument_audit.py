# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Independent span annotations and end-to-end coverage, revision and output contracts."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from datakeel.core.llm_data_models import TrainingSource
from datakeel.core.subdocument_models import SubdocumentLedgerRow, SubdocumentRequest
from datakeel.llm_data import subdocument
from datakeel.llm_data.subdocument import analyze_subdocuments
from datakeel.llm_data.subdocument_sources import FrozenSource, verified_lines

if TYPE_CHECKING:
    from collections.abc import Iterator
    from typing import BinaryIO

    from datakeel.llm_data.streaming import SourceLine

_CORPUS = Path(__file__).parent / "subdocument_corpus"
# Hand labels in decoded-field coordinates. The intended copies are the gauge passage
# and the intact negative-constant code block. The fox, owl and numeric variants are unique.
_PASSAGE = frozenset(
    {
        ("north", 1, "/instruction", 30, 62),
        ("north", 1, "/instruction", 64, 96),
        ("south", 1, "/text", 66, 101),
    }
)
_CODE = frozenset({("north", 2, "/messages/1/content", 29, 51), ("south", 2, "/output", 0, 22)})


def _source(file_id: str, path: Path) -> TrainingSource:
    return TrainingSource(file_id=file_id, path=str(path), filename=path.name)


def test_independent_corpus(tmp_path: Path) -> None:
    """Resolve all witnesses against independently marked JSONL passages and revisions."""
    sources = tuple(_source(k, _CORPUS / f"{k}.jsonl") for k in ("north", "south"))
    files = {s.file_id: Path(s.path).read_bytes() for s in sources}
    ledger = tmp_path / "evidence.jsonl"
    request = SubdocumentRequest(min_unit_chars=12)
    report = analyze_subdocuments(sources, request, ledger)
    assert report.complete
    assert [s.file_id for s in report.sources] == ["north", "south"]
    assert [s.coverage.short_units for s in report.sources] == [1, 1]
    counts = report.counts
    assert counts.indexed_units == 14
    assert counts.distinct_units == 11
    assert (counts.duplicate_groups, counts.duplicate_occurrences) == (2, 5)
    assert (counts.cross_source_groups, counts.cross_source_occurrences) == (2, 5)
    assert counts.cross_source_pairs == 3
    data = ledger.read_bytes()
    assert counts.ledger_sha256 == hashlib.sha256(data).hexdigest()
    assert counts.ledger_rows == len(data.splitlines()) == 5
    groups: defaultdict[str, set[tuple[str, int, str, int, int]]] = defaultdict(set)
    for raw in data.splitlines():
        entry = SubdocumentLedgerRow.model_validate_json(raw)
        w = entry.witness
        source = files[w.file_id]
        assert w.revision == hashlib.sha256(source).hexdigest()
        assert (
            w.line_sha256
            == hashlib.sha256(source.splitlines(keepends=True)[w.line - 1]).hexdigest()
        )
        groups[entry.group_id].add((w.file_id, w.line, w.field, w.start, w.end))
    assert {frozenset(members) for members in groups.values()} == {_PASSAGE, _CODE}
    reverse = analyze_subdocuments(sources[::-1], request, ledger)
    assert reverse.sources == report.sources[::-1]
    assert reverse.counts == counts
    assert ledger.read_bytes() == data
    for secret in ("Café", "value =", "west-facing"):
        assert secret not in data.decode() + report.model_dump_json()


def test_counts_survive_disabling_every_sample(tmp_path: Path) -> None:
    """Sampling is presentation-only, including for same-source repeated units."""
    source = _source("north", _CORPUS / "north.jsonl")
    request = SubdocumentRequest(min_unit_chars=12, group_sample_limit=0, witness_limit=0)
    report = analyze_subdocuments((source,), request, tmp_path / "ledger")
    assert report.counts.samples == ()
    assert report.counts.duplicate_groups == 1
    assert report.counts.ledger_rows == 2
    assert report.counts.cross_source_pairs == report.counts.cross_source_groups == 0


def test_every_skipped_record_or_unit_has_a_reason(tmp_path: Path) -> None:
    """An oversized line is fully drained, and scanning resumes at the next physical line."""
    src = tmp_path / "input"
    valid = b'{"text":"correct"}'
    malformed = [b"\xff", b'{"text":', b'{"text":"correct","text":"correct"}']
    records = [
        valid,
        *malformed,
        b"x" * 150_000,
        b'{"text":"0123456789"}',
        b'{"text":"```py\\nsome code"}',
        b'{"text":"x"}',
        valid,
    ]
    # Final physical line has no trailing LF.
    src.write_bytes(b"\n".join(records))
    request = SubdocumentRequest(min_unit_chars=2, max_unit_chars=8, max_line_bytes=48)
    ledger = tmp_path / "ledger"
    report = analyze_subdocuments((_source("observatory", src),), request, ledger)
    coverage = report.sources[0].coverage
    assert not report.complete
    assert (coverage.records, coverage.parsed_records, coverage.malformed_records) == (9, 5, 3)
    assert (coverage.oversized_lines, coverage.oversized_units, coverage.unclosed_fences) == (
        1,
        1,
        1,
    )
    assert (coverage.short_units, coverage.eligible_units, coverage.scratch_skipped_units) == (
        1,
        2,
        0,
    )
    rows = [
        SubdocumentLedgerRow.model_validate_json(line) for line in ledger.read_bytes().splitlines()
    ]
    assert [(r.witness.line, r.witness.line_sha256) for r in rows] == [
        (1, hashlib.sha256(valid + b"\n").hexdigest()),
        (9, hashlib.sha256(valid).hexdigest()),
    ]
    assert report.sources[0].sha256 == hashlib.sha256(src.read_bytes()).hexdigest()


def test_limited_scratch_accounts_for_every_eligible_unit(tmp_path: Path) -> None:
    """Even a full scratch index scans remaining files and reports omitted evidence."""
    paths = (tmp_path / "a", tmp_path / "b")
    for path in paths:
        with path.open("w") as output:
            for number in range(200):
                output.write(json.dumps({"text": f"Same phrase\n\nObservation {number}"}) + "\n")
    sources = tuple(_source(p.name, p) for p in paths)
    request = SubdocumentRequest(min_unit_chars=1, max_scratch_bytes=32_768)
    ledger = tmp_path / "ledger"
    report = analyze_subdocuments(sources, request, ledger)
    assert not report.complete
    assert 0 < report.scratch_bytes <= request.max_scratch_bytes
    assert report.counts.ledger_rows > 0
    assert [s.coverage.parsed_records for s in report.sources] == [200, 200]
    skipped = sum(s.coverage.scratch_skipped_units for s in report.sources)
    assert 0 < report.counts.indexed_units < 800
    assert skipped + report.counts.indexed_units == 800
    reversed_report = analyze_subdocuments(sources[::-1], request, ledger)
    assert report.sources == reversed_report.sources[::-1]
    assert report.counts == reversed_report.counts


def test_exact_local_selectors_and_ledger_aliases(tmp_path: Path) -> None:
    """Reject repeat IDs, physical files, output aliases, directories and empty selections."""
    path = tmp_path / "source"
    path.write_text('{"text":"sample"}\n')
    alias = tmp_path / "hardlink"
    alias.hardlink_to(path)
    symbolic = tmp_path / "link"
    symbolic.symlink_to(path)
    extra = tmp_path / "extra"
    extra.write_bytes(path.read_bytes())
    s = _source("main", path)
    ledger = tmp_path / "ledger"
    invalid = [
        ((), ledger),
        ((s, _source("main", extra)), ledger),
        ((s, _source("copy", alias)), ledger),
        ((s, _source("symlink", symbolic)), ledger),
        ((s,), path),
        ((s,), alias),
        ((s,), symbolic),
        ((_source(" ", path),), ledger),
        ((_source("folder", tmp_path),), ledger),
    ]
    for selection, output in invalid:
        with pytest.raises(ValueError, match=r"[Ss]ource|file|Ledger"):
            analyze_subdocuments(selection, SubdocumentRequest(), output)
    assert path.read_text() == '{"text":"sample"}\n'
    assert not ledger.exists()
    # Equal contents in separately selected physical files are legitimate cross-source witnesses.
    ok = analyze_subdocuments(
        (s, _source("extra", extra)), SubdocumentRequest(min_unit_chars=1), ledger
    )
    assert ok.counts.cross_source_pairs == 1


def test_changed_bytes_reject_entire_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Check bytes actually consumed, even if the edited file regains its initial revision."""
    path = tmp_path / "source"
    original = b'{"text":"original"}\n'
    path.write_bytes(original)
    ledger = tmp_path / "ledger"
    ledger.write_text("prior result")

    def change(source: FrozenSource, limit: int) -> Iterator[SourceLine]:
        source.path.write_bytes(b'{"text":"modified"}\n')
        for line in verified_lines(source, limit):
            yield line
            source.path.write_bytes(original)

    monkeypatch.setattr(subdocument, "verified_lines", change)
    with pytest.raises(ValueError, match="revision changed"):
        analyze_subdocuments((_source("file", path),), SubdocumentRequest(), ledger)
    assert ledger.read_text() == "prior result"
    assert path.read_bytes() == original


def test_ledger_failure_preserves_previous_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A partial write cannot replace evidence from a prior successful run."""
    ledger = tmp_path / "ledger"
    ledger.write_text("prior")

    def fail(_index: object, stream: BinaryIO) -> None:
        stream.write(b"partial")
        msg = "simulated write failure"
        raise OSError(msg)

    monkeypatch.setattr(subdocument.SubdocumentIndex, "summarize", fail)
    with pytest.raises(OSError, match="simulated write failure"):
        analyze_subdocuments((_source("n", _CORPUS / "north.jsonl"),), SubdocumentRequest(), ledger)
    assert ledger.read_text() == "prior"
    assert list(tmp_path.iterdir()) == [ledger]


@pytest.mark.parametrize(
    "params",
    [
        {"min_unit_chars": 0},
        {"max_unit_chars": 1},
        {"max_line_bytes": 0},
        {"scratch_cache_kib": 16_385},
        {"max_scratch_bytes": 0},
        {"witness_limit": 33},
        {"group_sample_limit": 101},
        {"profile": "mask-numbers"},
        {"extra": True},
    ],
)
def test_request_rejects_unsupported_contracts(params: dict[str, object]) -> None:
    """Fail invalid bounds and unknown versions before indexing any files."""
    with pytest.raises(ValidationError):
        SubdocumentRequest.model_validate(params)
