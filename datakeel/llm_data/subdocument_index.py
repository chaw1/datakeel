# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Count verified units on disk and stream canonical, source-witnessed occurrence groups."""

from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from itertools import groupby
from operator import itemgetter
from typing import TYPE_CHECKING, Literal

from datakeel.core.errors import BudgetError
from datakeel.core.subdocument_models import (
    SubdocumentCounts,
    SubdocumentGroup,
    SubdocumentLedgerRow,
    SubdocumentWitness,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path
    from typing import BinaryIO

    from datakeel.core.subdocument_models import SubdocumentRequest
    from datakeel.llm_data.subdocument_units import Unit

_PAGE_SIZE = 4096
_PREVIEW_CHARS = 48
# Header and one root page for each WITHOUT ROWID table.
_MIN_DB_BYTES = 3 * _PAGE_SIZE
_SCHEMA = """
CREATE TABLE units (
    digest BLOB NOT NULL, kind TEXT NOT NULL, normalized BLOB NOT NULL,
    gid INTEGER NOT NULL, chars INTEGER NOT NULL,
    PRIMARY KEY(digest, kind, normalized)
) WITHOUT ROWID;
CREATE TABLE occurrences (
    gid INTEGER NOT NULL, file_id TEXT NOT NULL, line INTEGER NOT NULL, field TEXT NOT NULL,
    start INTEGER NOT NULL, end INTEGER NOT NULL, revision TEXT NOT NULL, line_sha256 TEXT NOT NULL,
    PRIMARY KEY(gid, file_id, line, field, start, end)
) WITHOUT ROWID;
"""
_GROUPS = """
SELECT u.digest, u.kind, u.gid, u.chars, substr(u.normalized, 1, ?),
       (SELECT COUNT(*) FROM occurrences AS o WHERE o.gid = u.gid)
FROM units AS u ORDER BY u.digest, u.kind, u.normalized
"""
_OCCURRENCES = """
SELECT file_id, revision, line, line_sha256, field, start, end FROM occurrences
WHERE gid = ? ORDER BY file_id, line, field, start, end
"""
type _Occurrence = tuple[str, str, int, str, str, int, int]


class ScratchFull(BudgetError):  # noqa: N818  # Named after SQLite's recoverable FULL result.
    """An eligible occurrence could not fit in the disposable index."""


def _unit_digest(content: bytes) -> bytes:
    return hashlib.sha256(content).digest()


@dataclass(frozen=True)
class _Group:
    gid: int
    identity: str
    kind: Literal["prose", "code"]
    chars: int
    prefix: bytes
    count: int


def _masked_preview(group: _Group) -> str:
    # Reveal word boundaries, numeric positions and code layout, without copying source glyphs.
    prefix = group.prefix.decode("utf-8", errors="ignore")[:_PREVIEW_CHARS]
    shape: list[str] = []
    for char in prefix:
        if char in "\r\n\t ":
            shape.append(char)
        elif char.isdecimal():
            shape.append("#")
        else:
            shape.append("•")
    if group.chars > _PREVIEW_CHARS:
        shape.append("…")
    return "".join(shape)


class _Ledger:
    def __init__(self, output: BinaryIO) -> None:
        self.output = output
        self.hasher = hashlib.sha256()

    def group(
        self, group: _Group, rows: Iterator[_Occurrence], sample_limit: int
    ) -> SubdocumentGroup:
        representatives: list[SubdocumentWitness] = []
        others: list[SubdocumentWitness] = []
        seen = sources = cross_pairs = 0
        for _file_id, source_rows in groupby(rows, key=itemgetter(0)):
            sources += 1
            count = 0
            for row in source_rows:
                witness = SubdocumentWitness(
                    file_id=row[0],
                    revision=row[1],
                    line=row[2],
                    line_sha256=row[3],
                    field=row[4],
                    start=row[5],
                    end=row[6],
                )
                entry = SubdocumentLedgerRow(group_id=group.identity, witness=witness)
                data = (entry.model_dump_json() + "\n").encode()
                self.output.write(data)
                self.hasher.update(data)
                sample = representatives if count == 0 else others
                if len(sample) < sample_limit:
                    sample.append(witness)
                count += 1
            cross_pairs += seen * count
            seen += count
        return SubdocumentGroup(
            group_id=group.identity,
            kind=group.kind,
            occurrences=group.count,
            sources=sources,
            cross_source_pairs=cross_pairs,
            preview=_masked_preview(group),
            witnesses=tuple((representatives + others)[:sample_limit]),
        )


class SubdocumentIndex:
    """Maintain a disposable, page-capped database with one atomic write per occurrence."""

    def __init__(self, path: Path, request: SubdocumentRequest) -> None:
        """Reserve space for the schema only when its three root pages fit."""
        self.path = path
        self.request = request
        self._next_gid = 1
        self._db: sqlite3.Connection | None = None
        if request.max_scratch_bytes < _MIN_DB_BYTES:
            return
        db = sqlite3.connect(path)
        try:
            db.executescript(
                f"PRAGMA page_size={_PAGE_SIZE}; PRAGMA mmap_size=0;"
                f"PRAGMA cache_size=-{request.scratch_cache_kib};"
                f"PRAGMA max_page_count={request.max_scratch_bytes // _PAGE_SIZE};"
                "PRAGMA journal_mode=MEMORY; PRAGMA synchronous=OFF;"
                "PRAGMA locking_mode=EXCLUSIVE;"
            )
            db.executescript(_SCHEMA)
        except sqlite3.Error as error:
            db.close()
            if error.sqlite_errorcode == sqlite3.SQLITE_FULL:
                return
            raise
        self._db = db

    def close(self) -> None:
        """Release SQLite's page cache and scratch file handle."""
        if self._db is not None:
            self._db.close()

    def size_bytes(self) -> int:
        """Return the logical database file size, including allocated empty pages."""
        return self.path.stat().st_size if self.path.exists() else 0

    def add(self, unit: Unit, file_id: str, revision: str, line: int, line_sha256: str) -> None:
        """Index one eligible span, atomically resolving its digest against exact UTF-8 bytes."""
        db = self._db
        if db is None:
            raise ScratchFull
        normalized = unit.normalized.encode()
        key = (_unit_digest(normalized), unit.kind, normalized)
        try:
            with db:
                prior = db.execute(
                    "SELECT gid FROM units WHERE digest=? AND kind=? AND normalized=?", key
                ).fetchone()
                if prior is None:
                    gid = self._next_gid
                    self._next_gid += 1
                    db.execute(
                        "INSERT INTO units VALUES(?,?,?,?,?)", (*key, gid, len(unit.normalized))
                    )
                else:
                    gid = int(prior[0])
                db.execute(
                    "INSERT INTO occurrences VALUES(?,?,?,?,?,?,?,?)",
                    (gid, file_id, line, unit.field, unit.start, unit.end, revision, line_sha256),
                )
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode == sqlite3.SQLITE_FULL:
                raise ScratchFull from error
            raise

    def _groups(self) -> Iterator[_Group]:
        if self._db is None:
            return
        previous = None
        ordinal = 0
        cursor = self._db.execute(_GROUPS, (4 * _PREVIEW_CHARS,))
        for digest, kind, gid, chars, prefix, count in cursor:
            bucket = (bytes(digest), str(kind))
            ordinal = ordinal + 1 if bucket == previous else 0
            previous = bucket
            identity = f"{self.request.profile}:{kind}:{bucket[0].hex()}:{ordinal}"
            yield _Group(gid, identity, kind, chars, prefix, count)

    def summarize(self, ledger: BinaryIO) -> SubdocumentCounts:
        """Measure every indexed occurrence and emit one ledger row per repeated span."""
        writer = _Ledger(ledger)
        samples: list[SubdocumentGroup] = []
        indexed = distinct = duplicates = repeated = 0
        cross_groups = cross_occurrences = cross_pairs = 0
        for group in self._groups():
            distinct += 1
            indexed += group.count
            if group.count == 1:
                continue
            duplicates += 1
            repeated += group.count
            limit = (
                self.request.witness_limit if len(samples) < self.request.group_sample_limit else 0
            )
            evidence = writer.group(group, self._rows(group.gid), limit)
            if len(samples) < self.request.group_sample_limit:
                samples.append(evidence)
            if evidence.sources > 1:
                cross_groups += 1
                cross_occurrences += group.count
                cross_pairs += evidence.cross_source_pairs
        return SubdocumentCounts(
            indexed_units=indexed,
            distinct_units=distinct,
            duplicate_groups=duplicates,
            duplicate_occurrences=repeated,
            cross_source_groups=cross_groups,
            cross_source_occurrences=cross_occurrences,
            cross_source_pairs=cross_pairs,
            samples=tuple(samples),
            ledger_sha256=writer.hasher.hexdigest(),
            ledger_rows=repeated,
        )

    def _rows(self, gid: int) -> Iterator[_Occurrence]:
        if self._db is not None:
            yield from self._db.execute(_OCCURRENCES, (gid,))
