# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Measure a bounded audit of one common passage and one distinct fact in every record."""

import hashlib
import json
import platform
import resource
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from datakeel.core.llm_data_models import TrainingSource
from datakeel.core.subdocument_models import (
    SubdocumentLedgerRow,
    SubdocumentReport,
    SubdocumentRequest,
)
from datakeel.llm_data.subdocument import analyze_subdocuments

_COMMON = "The field notebook records a second reading at local noon."
_SOURCE_IDS = ("east", "west")
_SOURCE_HASHES = {
    10_000: (
        "ed2bf57f217d06043c3eff5a6574cb54a82c4eb74ef05cf338ebf882e97fae66",
        "f93328456676a4d4b355938fce7afb787bb1eeeb0b71c71ac4967396b51f7815",
    ),
    100_000: (
        "f280ef32e5ca976bab82621917f3f195ba18fc2e2b5aa69ff03c7b4c4ce0d853",
        "1cbf4458163b1d9dd0f577b8b3ad872445cb2dfd5e2cbbb09c4d8b3bdb56c6a1",
    ),
}
_CACHE_KIB = 512
_RSS_CEILING_BYTES = 256 * 1024 * 1024


def _corpus(directory: Path, total: int) -> tuple[str, ...]:
    hashes: list[str] = []
    for index, source_id in enumerate(_SOURCE_IDS):
        digest = hashlib.sha256()
        with (directory / f"{source_id}.jsonl").open("wb") as stream:
            for offset in range(total // 2):
                number = index * (total // 2) + offset
                fact = f"The thermometer accession number is {number:08d}."
                text = f"{_COMMON}\n\n{fact}"
                raw = (json.dumps({"text": text}, separators=(",", ":")) + "\n").encode()
                stream.write(raw)
                digest.update(raw)
        hashes.append(digest.hexdigest())
    assert tuple(hashes) == _SOURCE_HASHES[total]
    return tuple(hashes)


def _peak_bytes() -> int:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


def _measure(directory: Path) -> None:
    sources = [
        TrainingSource(file_id=key, filename=f"{key}.jsonl", path=str(directory / f"{key}.jsonl"))
        for key in _SOURCE_IDS
    ]
    request = SubdocumentRequest(
        scratch_cache_kib=_CACHE_KIB, group_sample_limit=1, witness_limit=2
    )
    baseline = _peak_bytes()
    started = time.perf_counter()
    report = analyze_subdocuments(sources, request, directory / "ledger.jsonl")
    elapsed = time.perf_counter() - started
    peak = _peak_bytes()
    measured = {
        "baseline_rss_bytes": baseline,
        "peak_rss_bytes": peak,
        "incremental_rss_bytes": peak - baseline,
        "seconds": round(elapsed, 3),
        "system": platform.platform(),
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "report": report.model_dump(mode="json"),
    }
    sys.stdout.write(json.dumps(measured) + "\n")


def _check_counts(report: SubdocumentReport, total: int, hashes: tuple[str, ...]) -> None:
    counts = report.counts
    assert report.complete
    assert tuple(s.file_id for s in report.sources) == _SOURCE_IDS
    assert tuple(s.sha256 for s in report.sources) == hashes
    for source in report.sources:
        assert source.coverage.records == source.coverage.parsed_records == total // 2
        assert source.coverage.eligible_units == total
    assert counts.indexed_units == 2 * total
    assert counts.distinct_units == total + 1
    assert counts.duplicate_groups == counts.cross_source_groups == 1
    assert counts.duplicate_occurrences == counts.cross_source_occurrences == total
    assert counts.cross_source_pairs == (total // 2) ** 2
    assert counts.ledger_rows == total
    (sample,) = counts.samples
    assert sample.occurrences == total
    assert sample.sources == 2
    assert sample.cross_source_pairs == counts.cross_source_pairs
    assert tuple(w.file_id for w in sample.witnesses) == _SOURCE_IDS
    assert all(w.line == 1 and w.field == "/text" for w in sample.witnesses)
    assert 0 < report.scratch_bytes <= report.request.max_scratch_bytes
    assert report.request.scratch_cache_kib == _CACHE_KIB


def _check_ledger(ledger: Path, total: int, hashes: tuple[str, ...]) -> str:
    digest = hashlib.sha256()
    entries = 0
    with ledger.open("rb") as stream:
        for entry in stream:
            source, line = divmod(entries, total // 2)
            row = SubdocumentLedgerRow.model_validate_json(entry)
            assert row.witness.file_id == _SOURCE_IDS[source]
            assert row.witness.revision == hashes[source]
            assert row.witness.line == line + 1
            assert (row.witness.field, row.witness.start, row.witness.end) == (
                "/text",
                0,
                len(_COMMON),
            )
            digest.update(entry)
            entries += 1
    assert entries == total
    return digest.hexdigest()


@pytest.mark.parametrize("total", [10_000, 100_000])
def test_full_scan_resource_matrix(tmp_path: Path, total: int) -> None:
    """Measure only the scanner in a fresh worker and independently verify the full ledger."""
    with TemporaryDirectory(dir=tmp_path) as temporary:
        directory = Path(temporary)
        hashes = _corpus(directory, total)
        command = [sys.executable, "-m", "tests.llm_data.test_subdocument_scale", temporary]
        result = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
        assert result.returncode == 0, result.stderr
        metrics = json.loads(result.stdout)
        report = SubdocumentReport.model_validate(metrics.pop("report"))
        _check_counts(report, total, hashes)
        ledger = directory / "ledger.jsonl"
        ledger_digest = _check_ledger(ledger, total, hashes)
        assert ledger_digest == report.counts.ledger_sha256
        assert 0 <= metrics["incremental_rss_bytes"] < _RSS_CEILING_BYTES
        metrics.update(
            records=total,
            cross_source_pairs=report.counts.cross_source_pairs,
            scratch_bytes=report.scratch_bytes,
            cache_kib=_CACHE_KIB,
            ledger_bytes=ledger.stat().st_size,
            ledger_sha256=ledger_digest,
            source_sha256=hashes,
        )
        sys.stdout.write(json.dumps(metrics, sort_keys=True) + "\n")


if __name__ == "__main__":
    _measure(Path(sys.argv[1]))
