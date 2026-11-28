# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Refute a registered compiler or a revision-equivalence hypothesis on private fixtures."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from time import perf_counter
from typing import Literal

from sqlglot.errors import SqlglotError

from datakeel.core.errors import DatakeelError
from datakeel.core.metric_models import CompiledQuery, MetricCard, QueryResult
from datakeel.core.metric_verify_models import (
    Difference,
    FixtureRows,
    MetricVerificationRequest,
    MetricVerificationResult,
    Outcome,
    SqlWitness,
    VerificationScope,
)
from datakeel.harness.metric_verify_fixture import MetricFixture, open_fixture
from datakeel.harness.metric_verify_reference import evaluate, results_equal
from datakeel.harness.metric_verify_sql import checked_query
from datakeel.metrics.compiler import compile_metric
from datakeel.metrics.verify_binding import fixture_digest, verification_scope
from datakeel.metrics.verify_candidates import candidate_instances, coverage_labels, validate_rows

_FAILURES = (ValueError, ArithmeticError, OSError, DatakeelError, SqlglotError)


@dataclass(frozen=True)
class _Mismatch:
    difference: Difference
    actual: QueryResult
    expected: QueryResult


def _compare(
    request: MetricVerificationRequest, rows: FixtureRows, actual: tuple[QueryResult, ...]
) -> _Mismatch | None:
    cards = _cards(request)
    if len(actual) != len(cards) or any(output.truncated for output in actual):
        msg = "Incomplete or truncated execution"
        raise ValueError(msg)
    references = tuple(evaluate(request, card, rows) for card in cards)
    for index, (card, observed, expected) in enumerate(zip(cards, actual, references, strict=True)):
        if not results_equal(
            observed,
            expected,
            ordered=request.ordered,
            approximate=card.definition.measure.aggregation in {"sum", "avg"},
        ):
            return _Mismatch("compiler" if index == 0 else "reference_compiler", observed, expected)
    if len(cards) > 1:
        approximate = any(card.definition.measure.aggregation in {"sum", "avg"} for card in cards)
        sql_agrees = results_equal(
            actual[0], actual[1], ordered=request.ordered, approximate=approximate
        )
        oracle_agrees = results_equal(
            references[0], references[1], ordered=request.ordered, approximate=approximate
        )
        cross_agrees = results_equal(
            actual[0], references[1], ordered=request.ordered, approximate=approximate
        )
        if sql_agrees != oracle_agrees or sql_agrees != cross_agrees:
            msg = "Revision comparison is ambiguous within the float tolerance"
            raise ValueError(msg)
        if not oracle_agrees:
            return _Mismatch("revision", actual[0], references[1])
    return None


def _cards(request: MetricVerificationRequest) -> tuple[MetricCard, ...]:
    reference = request.reference_metric
    if request.profile.unsupported_constraints or request.required_semantics:
        msg = "Unsupported fixture constraints or additional business semantics"
        raise ValueError(msg)
    if reference and (reference.definition.id, reference.definition.measure.table) != (
        request.metric.definition.id,
        request.metric.definition.measure.table,
    ):
        msg = "Revision comparison requires the same metric identity and generated table"
        raise ValueError(msg)
    return (request.metric, reference) if reference else (request.metric,)


def _checked(
    request: MetricVerificationRequest,
    cards: tuple[MetricCard, ...],
    queries: tuple[CompiledQuery, ...],
) -> tuple[CompiledQuery, ...]:
    if len(queries) != len(cards):
        msg = "Wrong number of captured metric revisions"
        raise ValueError(msg)
    for card, query in zip(cards, queries, strict=True):
        metric = card.definition
        if (query.metric_id, query.metric_version, query.source_id, query.tables) != (
            metric.id,
            metric.version,
            metric.measure.table.split("/")[0],
            [metric.measure.table],
        ):
            msg = "Compiled query evidence does not identify the frozen metric revision and table"
            raise ValueError(msg)
    return tuple(checked_query(query, request) for query in queries)


@dataclass
class _Run:
    request: MetricVerificationRequest
    scope: VerificationScope
    search: int = 0
    shrink: int = 0
    generation: float = 0
    execution: float = 0
    version: str | None = None
    coverage: set[str] = field(default_factory=set[str])
    cache: dict[FixtureRows, _Mismatch | None] = field(
        default_factory=dict[FixtureRows, _Mismatch | None]
    )

    def observe(
        self,
        fixture: MetricFixture,
        rows: FixtureRows,
        queries: tuple[CompiledQuery, ...],
        *,
        minimizing: bool = False,
    ) -> _Mismatch | None:
        if rows not in self.cache:
            if self.search + self.shrink >= self.request.max_instances:
                msg = "Instance budget exhausted before witness minimization finished"
                raise ValueError(msg)
            validate_rows(self.request.profile, rows)
            if minimizing:
                self.shrink += 1
            else:
                self.search += 1
            start = perf_counter()
            try:
                actual = fixture.execute(rows, queries, self.request.limits)
            finally:
                self.execution += perf_counter() - start
            self.cache[rows] = _compare(self.request, rows, actual)
            self.coverage.update(coverage_labels(self.request, rows))
        return self.cache[rows]

    def result(
        self, status: Outcome, *, witness: SqlWitness | None = None, reason: str | None = None
    ) -> MetricVerificationResult:
        binding: Literal["not_supplied", "current", "stale"] = "not_supplied"
        if self.request.prior_scope_digest:
            binding = (
                "current" if self.request.prior_scope_digest == self.scope.scope_digest else "stale"
            )
        return MetricVerificationResult(
            status=status,
            scope=self.scope,
            evidence_binding=binding,
            db_version=self.version,
            instances=self.search + self.shrink,
            minimization_instances=self.shrink,
            coverage=tuple(sorted(self.coverage)),
            generation_ms=self.generation * 1000,
            execution_ms=self.execution * 1000,
            witness=witness,
            reason=reason,
        )

    def candidates(self) -> Iterator[FixtureRows]:
        stream = iter(candidate_instances(self.request))
        for _ in range(self.request.max_instances):
            start = perf_counter()
            try:
                rows = next(stream, None)
            finally:
                self.generation += perf_counter() - start
            if rows is None:
                break
            if len(rows) > self.request.max_rows:
                msg = "Generated table exceeds the row bound"
                raise ValueError(msg)
            yield rows


def _minimize(
    run: _Run,
    fixture: MetricFixture,
    queries: tuple[CompiledQuery, ...],
    rows: FixtureRows,
    failure: _Mismatch,
) -> SqlWitness:
    while rows:
        for index in range(len(rows)):
            subset = rows[:index] + rows[index + 1 :]
            reduced = run.observe(fixture, subset, queries, minimizing=True)
            if reduced is not None and reduced.difference == failure.difference:
                rows, failure = subset, reduced
                break
        else:
            break
    return SqlWitness(
        request=run.request,
        scope=run.scope,
        db_version=run.version or "",
        rows=rows,
        fixture_digest=fixture_digest(run.request, rows),
        queries=queries,
        difference=failure.difference,
        actual=failure.actual,
        expected=failure.expected,
    )


def verify_metric(request: MetricVerificationRequest) -> MetricVerificationResult:
    """Compare native compiler output to the independent oracle under a shared hard budget."""
    run = _Run(request, verification_scope(request))
    try:
        cards = _cards(request)
        queries = tuple(
            compile_metric(card, list(request.dimensions), request.query) for card in cards
        )
        _checked(request, cards, queries)
        with open_fixture(request) as fixture:
            run.version = fixture.db_version
            run.scope = verification_scope(request, fixture.db_version)
            for rows in run.candidates():
                failure = run.observe(fixture, rows, queries)
                if failure is not None:
                    witness = _minimize(run, fixture, queries, rows, failure)
                    return run.result("COUNTEREXAMPLE", witness=witness)
            if not run.search:
                msg = "No admissible fixture was executed"
                raise ValueError(msg)
    except _FAILURES as exc:
        return run.result("UNRESOLVED", reason=str(exc))
    return run.result("NO_COUNTEREXAMPLE_WITHIN_BUDGET")


def replay_witness(witness: SqlWitness) -> MetricVerificationResult:
    """Rebuild just the recorded table and independently reproduce both observed outputs."""
    request = witness.request
    run = _Run(request, verification_scope(request))
    try:
        if verification_scope(
            request, witness.db_version
        ) != witness.scope or witness.fixture_digest != fixture_digest(request, witness.rows):
            msg = "Witness scope or fixture digest mismatch"
            raise ValueError(msg)
        if len(witness.rows) > request.max_rows:
            msg = "Witness exceeds frozen row bound"
            raise ValueError(msg)
        queries = _checked(request, _cards(request), witness.queries)
        with open_fixture(request) as fixture:
            run.version = fixture.db_version
            run.scope = verification_scope(request, fixture.db_version)
            failure = run.observe(fixture, witness.rows, queries)
        if failure is None or not _reproduced(request, failure, witness):
            msg = "Recorded disagreement or outputs did not reproduce"
            raise ValueError(msg)
    except _FAILURES as exc:
        return run.result("UNRESOLVED", reason=str(exc))
    reproduced = witness.model_copy(
        update={
            "scope": run.scope,
            "db_version": run.version,
            "actual": failure.actual,
            "expected": failure.expected,
        }
    )
    return run.result("COUNTEREXAMPLE", witness=reproduced)


def _reproduced(
    request: MetricVerificationRequest, failure: _Mismatch, witness: SqlWitness
) -> bool:
    return (
        failure.difference == witness.difference
        and results_equal(
            failure.actual, witness.actual, ordered=request.ordered, approximate=False
        )
        and results_equal(
            failure.expected, witness.expected, ordered=request.ordered, approximate=False
        )
    )
