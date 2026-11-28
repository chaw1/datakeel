# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""A quota-limited private SQLite index for exact identities and cluster membership."""

from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, NamedTuple, cast

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator

    from datakeel.core.corpus_shift import ShiftFile
    from datakeel.llm_data.shift_rows import ShiftRow

_PAGE_SIZE = 4096
_SCHEMA = """
CREATE TABLE docs (
  id TEXT PRIMARY KEY, cluster BLOB NOT NULL, source TEXT NOT NULL, language TEXT NOT NULL,
  task TEXT NOT NULL, revision TEXT NOT NULL, origin TEXT NOT NULL,
  generator TEXT NOT NULL, category TEXT NOT NULL,
  review_ref TEXT
) WITHOUT ROWID;
CREATE UNIQUE INDEX review_ref_unique ON docs(review_ref) WHERE review_ref IS NOT NULL;
CREATE INDEX cluster_order ON docs(cluster, id, source, language, task, category);
"""
_INSERT = "INSERT INTO docs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO NOTHING"
_PRIOR = """SELECT cluster, source, language, task, revision, origin, generator,
                   category, review_ref
            FROM docs WHERE id = ?"""
_CLUSTERS = """SELECT cluster, source, language, task, category FROM docs INDEXED BY cluster_order
               ORDER BY cluster, id"""


class ClusterMember(NamedTuple):
    """Stream one member in (cluster, private stable ID) order for all group projections."""

    cluster: bytes
    source: str
    language: str
    task: str
    category: str


class ShiftStore:
    """Store no source training text and allocate pages only inside the hard disk budget."""

    def __init__(self, db: sqlite3.Connection, budget: int) -> None:
        """Disable sidecars and unbudgeted disk sorts before creating tables and indexes."""
        pages = budget // _PAGE_SIZE
        if not pages:
            msg = "SQLite scratch quota exceeded"
            raise ValueError(msg)
        self.db = db
        db.execute("PRAGMA page_size=4096")
        db.execute(f"PRAGMA max_page_count={pages:d}")
        db.execute("PRAGMA journal_mode=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("PRAGMA cache_size=-16384")
        db.execute("PRAGMA mmap_size=0")
        db.executescript(_SCHEMA)

    def insert(self, row: ShiftRow, file: ShiftFile) -> bool:
        """Count a repeated stable ID only once and reject conflicting projections or aliases."""
        values = (
            row.cluster,
            file.source,
            file.language,
            file.task,
            file.revision,
            file.origin,
            file.generator,
            row.category,
            row.review_ref,
        )
        try:
            changed = self.db.execute(_INSERT, (row.identity, *values)).rowcount
        except sqlite3.IntegrityError as error:
            msg = "A review_ref must identify just one document per snapshot"
            raise ValueError(msg) from error
        if changed:
            return True
        if self.db.execute(_PRIOR, (row.identity,)).fetchone() != values:
            msg = "Conflicting rows share a stable document id"
            raise ValueError(msg)
        return False

    def members(self) -> Iterator[ClusterMember]:
        """Use one index-ordered cursor without an external GROUP BY or ORDER BY sort."""
        for result in self.db.execute(_CLUSTERS):
            yield ClusterMember(*cast("tuple[bytes, str, str, str, str]", result))

    def size_bytes(self) -> int:
        """Return the high water mark of this append-only, sidecar-free database."""
        self.db.commit()
        return int(self.db.execute("PRAGMA page_count").fetchone()[0]) * _PAGE_SIZE


@contextmanager
def scratch_store(budget: int) -> Generator[ShiftStore]:
    """Close and remove private scratch, including after failed validation or SQLITE_FULL."""
    try:
        with (
            TemporaryDirectory(prefix="datakeel-shift-") as directory,
            closing(sqlite3.connect(Path(directory) / "scan.sqlite")) as db,
        ):
            yield ShiftStore(db, budget)
    except sqlite3.Error as error:
        if getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL:
            msg = "SQLite scratch quota exceeded or disk full"
        else:
            msg = "SQLite scratch index unavailable"
        raise ValueError(msg) from error
