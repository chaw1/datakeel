# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Admit only deterministic registered-table expressions for captured SQL replay."""

import re
from datetime import date
from functools import lru_cache
from typing import Literal
from urllib.parse import unquote

import sqlglot
from sqlglot import exp
from sqlglot.tokenizer_core import TokenType

from datakeel.core.metric_models import CompiledQuery, Scalar
from datakeel.core.metric_verify_models import MetricVerificationRequest
from datakeel.metrics.sql_safety import validate_select
from datakeel.metrics.time_grouping import time_group

type _Dialect = Literal["sqlite", "postgres"]
_PLAIN = frozenset(
    {
        exp.Select,
        exp.From,
        exp.Table,
        exp.Column,
        exp.Identifier,
        exp.Alias,
        exp.Where,
        exp.Group,
        exp.Order,
        exp.Ordered,
        exp.Paren,
        exp.And,
        exp.Or,
        exp.EQ,
        exp.Is,
        exp.Not,
        exp.NEQ,
        exp.LT,
        exp.LTE,
        exp.GT,
        exp.GTE,
        exp.Null,
        exp.In,
        exp.Literal,
        exp.Placeholder,
        exp.Count,
        exp.Distinct,
        exp.Sum,
        exp.Avg,
        exp.Min,
        exp.Max,
        exp.Star,
        exp.Div,
        exp.Sub,
        exp.Add,
        exp.Mul,
    }
)


@lru_cache(maxsize=32)
def _buckets(dialect: _Dialect, names: tuple[str, ...]) -> frozenset[exp.Expr]:
    # Match complete known calendar expressions, including format strings and modifiers.
    # An arbitrary date function may read the wall clock even inside a read-only SELECT.
    grains: tuple[Literal["day", "month", "quarter", "year"], ...] = (
        "day",
        "month",
        "quarter",
        "year",
    )
    expressions = (
        time_group(exp.column(name, quoted=True), grain, dialect)
        for name in names
        for grain in grains
    )
    return frozenset(
        sqlglot.parse_one(item.sql(dialect=dialect), read=dialect) for item in expressions
    )


@lru_cache(maxsize=2)
def _boundary(dialect: _Dialect) -> exp.Expr:
    term = "DATE(:p)" if dialect == "sqlite" else "DATE_TRUNC('day', CAST(:p AS TIMESTAMP))"
    return sqlglot.parse_one(term, read=dialect)


def _calendar_bound(term: exp.Expr, query: CompiledQuery) -> bool:
    if not isinstance(term, (exp.Date, exp.TimestampTrunc)):
        return False
    marker = term.find(exp.Placeholder)
    if marker is None:
        return False
    value = query.parameters.get(marker.name)
    if not isinstance(value, str):
        return False
    normalized = term.copy()
    for parameter in normalized.find_all(exp.Placeholder):
        parameter.replace(exp.Placeholder(this="p"))
    return normalized == _boundary(query.dialect) and date.fromisoformat(value).isoformat() == value


def _group_safe(expression: exp.Expr, groups: set[exp.Expr]) -> bool:
    """Exclude bare columns whose value depends on which input row represents a group."""
    return not any(
        isinstance(node, (exp.Column, exp.Star)) and node not in groups
        for node in expression.walk(prune=lambda n: n in groups or isinstance(n, exp.AggFunc))
    )


def _sort_key(term: exp.Expr, projections: list[exp.Expr]) -> exp.Expr:
    if isinstance(term, exp.Literal) and term.is_int:
        ordinal = int(term.this)
        if 1 <= ordinal <= len(projections):
            return projections[ordinal - 1].unalias()
        msg = "ORDER BY position outside the projection"
        raise ValueError(msg)
    if isinstance(term, exp.Column) and not term.table:
        matches = {item.unalias() for item in projections if item.output_name == term.name}
        if len(matches) > 1:
            msg = "Ambiguous ORDER BY output name"
            raise ValueError(msg)
        if matches:
            return matches.pop()
    return term


def _check_groups(statement: exp.Select, buckets: frozenset[exp.Expr], *, ordered: bool) -> None:
    group = statement.args.get("group")
    groups: set[exp.Expr] = set(group.expressions) if isinstance(group, exp.Group) else set()
    if any(not isinstance(key, exp.Column) and key not in buckets for key in groups):
        msg = "Unsupported group key in captured metric SQL"
        raise ValueError(msg)
    order = statement.args.get("order")
    sorts: set[exp.Expr] = (
        {_sort_key(term.this, statement.expressions) for term in order.expressions}
        if isinstance(order, exp.Order)
        else set()
    )
    projections = {item.unalias() for item in statement.expressions}
    aggregate = statement.find(exp.AggFunc) is not None
    if (groups or aggregate) and not all(_group_safe(term, groups) for term in projections | sorts):
        msg = "Bare column in grouped or aggregated metric SQL"
        raise ValueError(msg)
    # For a global aggregate there is a single output row. In a plain SELECT,
    # ordering all projected values suffices: ties consist of identical rows.
    required = groups if groups or aggregate else projections
    if ordered and not required <= sorts:
        msg = "Ordered metric SQL needs a deterministic order covering every group key"
        raise ValueError(msg)


def _check_tree(
    statement: exp.Select, query: CompiledQuery, request: MetricVerificationRequest
) -> None:
    table_name = request.metric.definition.measure.table
    _, schema, table = table_name.split("/")
    tables = list(statement.find_all(exp.Table))
    if len(tables) != 1 or (tables[0].catalog, tables[0].db, tables[0].name) != (
        "",
        unquote(schema),
        unquote(table),
    ):
        msg = "Captured query must select from the generated table"
        raise ValueError(msg)
    temporal = tuple(c.name for c in request.profile.columns if c.kind in {"date", "timestamp"})
    buckets = _buckets(query.dialect, temporal)

    def calendar(node: exp.Expr) -> bool:
        return node in buckets or _calendar_bound(node, query)

    if any(
        type(node) not in _PLAIN and not calendar(node) for node in statement.walk(prune=calendar)
    ):
        msg = "Unsupported or nondeterministic expression in captured metric SQL"
        raise ValueError(msg)
    _check_groups(statement, buckets, ordered=request.ordered)
    if len(list(statement.find_all(exp.Select))) != 1:
        msg = "Nested statements are outside the registered-metric grammar"
        raise ValueError(msg)
    columns = {column.name for column in request.profile.columns}
    aliases = {item.output_name for item in statement.expressions}
    if any(
        col.name not in columns
        and not (isinstance(col.parent, exp.Ordered) and not col.table and col.name in aliases)
        for col in statement.find_all(exp.Column)
    ):
        msg = "Query references a field outside the frozen profile"
        raise ValueError(msg)


def _binds(node: exp.Expr, parameters: dict[str, Scalar]) -> exp.Expr:
    if isinstance(node, exp.Placeholder):
        if not re.fullmatch(r"p[0-9]+", node.name) or node.name not in parameters:
            msg = "Invalid metric bind name"
            raise ValueError(msg)
        return exp.Var(this=f":{node.name}")
    return node


def _native_tokens(sql: str, dialect: _Dialect) -> tuple[str, ...]:
    """Compare native spellings across a checked re-render, keeping quoted values exact."""
    tokens = sqlglot.tokenize(sql, read=dialect)
    spellings: list[str] = []
    for token in tokens:
        spelling = sql[token.start : token.end + 1]
        if spelling.isascii() and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9\s]*", spelling):
            spelling = " ".join(spelling.lower().split())
        # PostgreSQL accepts case-insensitive precision names in DATE_TRUNC;
        # SQLGlot capitalizes only this argument of the production bucket/bound.
        if (
            dialect == "postgres"
            and spellings[-2:] == ["date_trunc", "("]
            and token.token_type == TokenType.STRING
            and spelling.lower() in {"'day'", "'month'", "'quarter'", "'year'"}
        ):
            spelling = spelling.lower()
        spellings.append(spelling)
    return tuple(spellings)


def checked_query(query: CompiledQuery, request: MetricVerificationRequest) -> CompiledQuery:
    """Render a checked single-table tree for replay, retaining named scalar binds."""
    if query.dialect != request.query.dialect:
        msg = "Captured dialect differs from the selected fixture"
        raise ValueError(msg)
    statement = validate_select(query.sql, query.dialect)
    _check_tree(statement, query, request)
    for marker in statement.find_all(exp.Placeholder):
        marker.replace(_binds(marker, query.parameters))
    rendered = statement.sql(dialect=query.dialect, comments=False)
    if rendered != query.sql and _native_tokens(rendered, query.dialect) != _native_tokens(
        query.sql, query.dialect
    ):
        msg = "Captured SQL would change during native dialect serialization"
        raise ValueError(msg)
    return query.model_copy(update={"sql": rendered})
