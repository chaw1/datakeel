# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Materialize generated rows locally and query them via the protected production executor."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING
from urllib.parse import unquote

from sqlalchemy import (
    DDL,
    URL,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Double,
    Integer,
    MetaData,
    PrimaryKeyConstraint,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    text,
)
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.schema import CreateSchema

from datakeel.harness.metric_verify_fixture_pg import postgres_urls
from datakeel.metrics.execution import execute_queries
from datakeel.metrics.verify_constraints import validate_profile, validate_rows

if TYPE_CHECKING:
    from collections.abc import Generator
    from typing import Any

    from sqlalchemy.engine import Connection, Engine

    from datakeel.core.metric_models import CompiledQuery, QueryLimits, QueryResult, Scalar
    from datakeel.core.metric_verify_models import (
        FixtureColumn,
        FixtureRows,
        MetricVerificationRequest,
    )

_TABLE_PARTS = 3
_PG_IDENTIFIER_BYTES = 63


def _table_name(request: MetricVerificationRequest) -> tuple[str, str]:
    parts = request.metric.definition.measure.table.split("/")
    if len(parts) != _TABLE_PARTS or not all(parts):
        msg = "Fixture needs one source/schema/table identity"
        raise ValueError(msg)
    schema, table = map(unquote, parts[1:])
    names = (schema, table, *(col.name for col in request.profile.columns))
    if any(not name or "\x00" in name for name in names):
        msg = "Fixture SQL identifiers must be nonempty and contain no NUL"
        raise ValueError(msg)
    if request.query.dialect == "sqlite" and schema.casefold() != "main":
        msg = "The isolated SQLite fixture only supports its main schema"
        raise ValueError(msg)
    if request.query.dialect == "postgres":
        if schema.lower().startswith("pg_") or schema.lower() == "information_schema":
            msg = "System schemas are unavailable in generated PostgreSQL fixtures"
            raise ValueError(msg)
        if any(len(name.encode()) > _PG_IDENTIFIER_BYTES for name in names):
            msg = "PostgreSQL would truncate a fixture identifier"
            raise ValueError(msg)
    return schema, table


def _column_type(
    column: FixtureColumn, dialect: str
) -> Boolean | Date | DateTime | Integer | Double[float] | Text:
    if dialect == "postgres":
        if column.kind == "timestamp":
            return DateTime(timezone=False)
        if column.kind == "date":
            return Date()
    if column.kind == "boolean":
        return Boolean(create_constraint=True)
    return {"integer": Integer(), "real": Double[float]()}.get(column.kind, Text())


def _table(request: MetricVerificationRequest) -> Table:
    profile = request.profile
    validate_profile(profile)
    schema, name = _table_name(request)
    table = Table(name, MetaData(), schema=schema, quote=True, quote_schema=True)
    fields: dict[str, Column[Any]] = {}
    for index, spec in enumerate(profile.columns):
        field: Column[Any] = Column(
            spec.name,
            _column_type(spec, request.query.dialect),
            key=f"c{index}",
            quote=True,
            nullable=spec.nullable and spec.name not in profile.primary_key,
            unique=spec.unique,
            autoincrement=False,
        )
        fields[spec.name] = field
        table.append_column(field)
        if spec.minimum is not None:
            table.append_constraint(CheckConstraint(field >= spec.minimum))
        if spec.maximum is not None:
            table.append_constraint(CheckConstraint(field <= spec.maximum))
    if profile.primary_key:
        table.append_constraint(PrimaryKeyConstraint(*(fields[k] for k in profile.primary_key)))
    for key in profile.unique_keys:
        table.append_constraint(UniqueConstraint(*(fields[k] for k in key)))
    return table


def _initialize(connection: Connection, table: Table, dialect: str) -> str:
    if dialect == "postgres" and table.schema:
        connection.execute(CreateSchema(table.schema, if_not_exists=True))
    table.create(connection)
    if dialect == "postgres":
        connection.execute(text("CREATE ROLE metric_reader LOGIN"))
        connection.execute(DDL("GRANT USAGE ON SCHEMA %(schema)s TO metric_reader").against(table))
        connection.execute(DDL("GRANT SELECT ON %(fullname)s TO metric_reader").against(table))
        return str(connection.scalar(text("SHOW server_version")))
    return str(connection.scalar(text("SELECT sqlite_version()")))


def _bind(column: FixtureColumn, value: Scalar, dialect: str) -> Scalar | date:
    if dialect == "postgres" and isinstance(value, str):
        if column.kind == "date":
            return date.fromisoformat(value)
        if column.kind == "timestamp":
            return datetime.fromisoformat(value)
    return value


@dataclass(frozen=True)
class MetricFixture:
    """Own the generated table and its connection within the open_fixture context."""

    _request: MetricVerificationRequest
    _writer: Engine
    _table: Table
    _reader: URL
    db_version: str

    def execute(
        self, rows: FixtureRows, queries: tuple[CompiledQuery, ...], limits: QueryLimits
    ) -> tuple[QueryResult, ...]:
        """Install one legal instance atomically and read all queries in a single snapshot."""
        if len(rows) > self._request.max_rows:
            msg = "Fixture exceeds the requested row budget"
            raise ValueError(msg)
        dialect = self._request.query.dialect
        if any(query.dialect != dialect for query in queries):
            msg = "Compiled dialect differs from the physical fixture"
            raise ValueError(msg)
        profile = self._request.profile
        validate_rows(profile, rows)
        with self._writer.begin() as connection:
            connection.execute(self._table.delete())
            if rows:
                connection.execute(
                    self._table.insert(),
                    [
                        {
                            f"c{i}": _bind(spec, row[i], dialect)
                            for i, spec in enumerate(profile.columns)
                        }
                        for row in rows
                    ],
                )
        return execute_queries(self._reader.render_as_string(), queries, limits)


@contextmanager
def _urls(request: MetricVerificationRequest, directory: Path) -> Generator[tuple[URL, URL]]:
    if request.query.dialect == "postgres":
        with postgres_urls(directory) as pair:
            yield pair
    else:
        url = URL.create("sqlite", database=str(directory / "fixture.sqlite"))
        yield url, url


@contextmanager
def open_fixture(request: MetricVerificationRequest) -> Generator[MetricFixture]:
    """Build a private scratch database and discard it after the verification case."""
    table = _table(request)
    with (
        TemporaryDirectory(prefix="dk-metric-") as temporary,
        _urls(request, Path(temporary)) as (write_url, read_url),
    ):
        engine = create_engine(
            write_url, connect_args={"timeout": request.limits.timeout_ms / 1000}
        )
        try:
            with engine.begin() as connection:
                version = _initialize(connection, table, request.query.dialect)
            yield MetricFixture(request, engine, table, read_url, version)
        except SQLAlchemyError as exc:
            msg = f"Generated fixture operation failed: {type(exc).__name__}"
            raise ValueError(msg) from exc
        finally:
            engine.dispose()
