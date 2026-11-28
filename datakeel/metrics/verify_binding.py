# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Bind offline evidence to canonical contracts, suite version and fixture contents."""

import hashlib
import json

from datakeel.core.metric_verify_models import (
    FixtureRows,
    MetricVerificationRequest,
    VerificationScope,
)


def _digest(value: object) -> str:
    canonical = json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def verification_scope(
    request: MetricVerificationRequest, db_version: str | None = None
) -> VerificationScope:
    """Bind metadata as well as executable semantics, without reusing a prior verdict."""
    reference = request.reference_metric
    contract = request.model_dump(mode="json", exclude={"prior_scope_digest"})
    return VerificationScope(
        dialect=request.query.dialect,
        metric_version=request.metric.definition.version,
        definition_digest=_digest(request.metric.definition.model_dump(mode="json")),
        reference_version=reference.definition.version if reference else None,
        reference_digest=_digest(reference.definition.model_dump(mode="json"))
        if reference
        else None,
        request_digest=_digest(request.query.model_dump(mode="json")),
        profile_digest=_digest(request.profile.model_dump(mode="json")),
        scope_digest=_digest(("datakeel-metric-verify-v1", db_version, contract)),
        seed=request.seed,
        max_instances=request.max_instances,
        max_rows=request.max_rows,
    )


def fixture_digest(request: MetricVerificationRequest, rows: FixtureRows) -> str:
    """Bind exact generated values and their physical column positions to the table."""
    return _digest((request.metric.definition.measure.table, request.profile.model_dump(), rows))
