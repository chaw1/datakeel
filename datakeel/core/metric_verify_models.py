# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Portable inputs and evidence for bounded registered-metric verification."""

from math import isfinite
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from datakeel.core.metric_models import (
    CompiledQuery,
    CompileRequest,
    DimensionDefinition,
    MetricCard,
    QueryLimits,
    QueryResult,
    Scalar,
)
from datakeel.core.models import BoundaryModel

type FixtureRows = tuple[tuple[Scalar, ...], ...]
type Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
type Difference = Literal["compiler", "reference_compiler", "revision"]
type Outcome = Literal["COUNTEREXAMPLE", "NO_COUNTEREXAMPLE_WITHIN_BUDGET", "UNRESOLVED"]


class FixtureColumn(BoundaryModel):
    """Describe one physical column and optional inclusive numeric CHECK bounds."""

    name: str = Field(min_length=1)
    kind: Literal["integer", "real", "boolean", "text", "date", "timestamp"]
    nullable: bool = True
    unique: bool = False
    minimum: int | float | None = Field(default=None, allow_inf_nan=False)
    maximum: int | float | None = Field(default=None, allow_inf_nan=False)


class FixtureProfile(BoundaryModel):
    """Freeze physical column order and supported single-table constraints."""

    columns: tuple[FixtureColumn, ...] = Field(min_length=1)
    primary_key: tuple[str, ...] = ()
    unique_keys: tuple[tuple[str, ...], ...] = ()
    unsupported_constraints: tuple[str, ...] = ()


class MetricVerificationRequest(BoundaryModel):
    """Bind one query to its metric revision and an optional historical comparator."""

    metric: MetricCard
    query: CompileRequest
    profile: FixtureProfile
    dimensions: tuple[DimensionDefinition, ...] = ()
    reference_metric: MetricCard | None = None
    prior_scope_digest: Digest | None = None
    required_semantics: tuple[str, ...] = ()
    seed: int = 0
    max_instances: int = Field(default=64, ge=1, le=64)
    max_rows: int = Field(default=8, ge=1, le=8)
    ordered: bool = False
    limits: QueryLimits = Field(default_factory=QueryLimits)

    @model_validator(mode="after")
    def portable_literals(self) -> Self:
        """Require finite JSON numbers for reproducible, strictly typed predicate binds."""
        filters = [*self.metric.definition.filters, *self.query.filters]
        if self.reference_metric:
            filters.extend(self.reference_metric.definition.filters)
        values = [s.value for s in self.query.slices]
        for condition in filters:
            values.extend(
                condition.value if isinstance(condition.value, list) else [condition.value]
            )
        if any(isinstance(v, float) and not isfinite(v) for v in values):
            msg = "Verification literals must be finite JSON scalars"
            raise ValueError(msg)
        return self


class VerificationScope(BoundaryModel):
    """Identify the finite search and approved definitions behind an observation."""

    dialect: Literal["sqlite", "postgres"]
    metric_version: int
    definition_digest: Digest
    reference_version: int | None = None
    reference_digest: Digest | None = None
    profile_digest: Digest
    request_digest: Digest
    scope_digest: Digest
    seed: int
    max_instances: int
    max_rows: int


class SqlWitness(BoundaryModel):
    """Carry both the failing SQL and its independently checkable minimal fixture."""

    request: MetricVerificationRequest
    scope: VerificationScope
    db_version: str
    rows: FixtureRows = Field(max_length=8)
    fixture_digest: Digest
    queries: tuple[CompiledQuery, ...] = Field(min_length=1, max_length=2)
    difference: Difference
    actual: QueryResult
    expected: QueryResult


class MetricVerificationResult(BoundaryModel):
    """Separate concrete refutations, bounded agreement and inconclusive runs."""

    status: Outcome
    scope: VerificationScope
    evidence_binding: Literal["not_supplied", "current", "stale"]
    db_version: str | None = None
    instances: int = 0
    minimization_instances: int = 0
    coverage: tuple[str, ...] = ()
    generation_ms: float = 0
    execution_ms: float = 0
    reason: str | None = None
    witness: SqlWitness | None = None

    @model_validator(mode="after")
    def consistent_outcome(self) -> Self:
        """Require the evidence appropriate to each outcome and honor the scope budget."""
        if (
            (self.status == "COUNTEREXAMPLE") != (self.witness is not None)
            or (self.status == "UNRESOLVED") != (self.reason is not None)
            or not 0 <= self.minimization_instances <= self.instances <= self.scope.max_instances
        ):
            msg = "Verification outcome, evidence and executed budget must agree"
            raise ValueError(msg)
        return self
