# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Offline, source-witnessed subdocument overlap analysis."""

from __future__ import annotations

import os
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory, mkstemp
from typing import TYPE_CHECKING

from datakeel.core.subdocument_models import (
    SubdocumentCoverage,
    SubdocumentReport,
    SubdocumentSourceReport,
)
from datakeel.llm_data.subdocument_index import ScratchFull, SubdocumentIndex
from datakeel.llm_data.subdocument_sources import FrozenSource, freeze_sources, verified_lines
from datakeel.llm_data.subdocument_units import iter_units

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence
    from typing import BinaryIO

    from datakeel.core.llm_data_models import TrainingSource
    from datakeel.core.subdocument_models import SubdocumentRequest
    from datakeel.llm_data.streaming import SourceLine
    from datakeel.llm_data.subdocument_units import Unit


@dataclass
class _Coverage:
    records: int = 0
    parsed_records: int = 0
    malformed_records: int = 0
    oversized_lines: int = 0
    short_units: int = 0
    oversized_units: int = 0
    unclosed_fences: int = 0
    eligible_units: int = 0
    scratch_skipped_units: int = 0


@dataclass
class _Scan:
    index: SubdocumentIndex
    request: SubdocumentRequest
    full: bool = False

    def record(self, source: FrozenSource, line: SourceLine, coverage: _Coverage) -> None:
        coverage.records += 1
        if line.oversized:
            coverage.oversized_lines += 1
            return
        units = iter_units(line.raw, self.request)
        # Pull parse errors only from the parser. Storage and ledger failures must surface.
        while True:
            try:
                unit = next(units)
            except StopIteration:
                coverage.parsed_records += 1
                return
            except (ValueError, TypeError, RecursionError):
                coverage.malformed_records += 1
                return
            match unit.status:
                case "short":
                    coverage.short_units += 1
                case "oversized_unit":
                    coverage.oversized_units += 1
                case "unclosed_fence":
                    coverage.unclosed_fences += 1
                case "eligible":
                    coverage.eligible_units += 1
                    coverage.scratch_skipped_units += int(not self.store(unit, source, line))

    def store(self, unit: Unit, source: FrozenSource, line: SourceLine) -> bool:
        if self.full:
            return False
        try:
            self.index.add(unit, source.file_id, source.sha256, line.number, line.digest)
        except ScratchFull:
            self.full = True
            return False
        return True

    def source(self, source: FrozenSource) -> SubdocumentSourceReport:
        coverage = _Coverage()
        for line in verified_lines(source, self.request.max_line_bytes):
            self.record(source, line, coverage)
        return SubdocumentSourceReport(
            file_id=source.file_id,
            sha256=source.sha256,
            size_bytes=source.size_bytes,
            coverage=SubdocumentCoverage(**asdict(coverage)),
        )


def _complete(source: SubdocumentSourceReport) -> bool:
    c = source.coverage
    return not (
        c.malformed_records
        or c.oversized_lines
        or c.oversized_units
        or c.unclosed_fences
        or c.scratch_skipped_units
    )


@contextmanager
def _publish(path: Path) -> Generator[BinaryIO]:
    # A failed run cannot truncate a prior ledger. Keep sensitive evidence mode 0600.
    descriptor, name = mkstemp(dir=path.parent, prefix=".subdocument-")
    staging = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as ledger:
            yield ledger
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)


def analyze_subdocuments(
    sources: Sequence[TrainingSource], request: SubdocumentRequest, ledger_path: Path
) -> SubdocumentReport:
    """Audit explicitly selected JSONL files and atomically publish the occurrence ledger.

    The manifest records selection order. Indexing in source-ID order makes even the
    retained prefix of a disk-limited audit reproducible when callers permute inputs.
    """
    manifest = freeze_sources(sources, ledger_path)
    with (
        TemporaryDirectory(prefix="datakeel-subdocument-") as temporary,
        closing(SubdocumentIndex(Path(temporary) / "index.sqlite", request)) as index,
    ):
        scan = _Scan(index, request)
        reports = {s.file_id: scan.source(s) for s in sorted(manifest, key=lambda s: s.file_id)}
        with _publish(ledger_path) as ledger:
            counts = index.summarize(ledger)
            return SubdocumentReport(
                request=request,
                sources=tuple(reports[s.file_id] for s in manifest),
                complete=all(_complete(s) for s in reports.values()),
                counts=counts,
                scratch_bytes=index.size_bytes(),
            )
