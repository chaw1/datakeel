# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Evaluate a versioned golden suite and persist its measured comparison report."""

from decimal import Decimal
from pathlib import Path
from typing import Literal

from datakeel.actions.policy import digest
from datakeel.core.errors import ValidationError
from datakeel.core.harness_eval import EvalReport
from datakeel.core.models import new_id, utcnow
from datakeel.harness.cases import load_cases
from datakeel.harness.execution import run_case
from datakeel.harness.selection import select_cases
from datakeel.routing.config import price_for
from datakeel.storage.database import Database
from datakeel.storage.harness_evaluations import save_evaluation


def run_evaluation(
    db: Database,
    provider: Literal["fake", "openai", "anthropic"] = "fake",
    golden_dir: Path | None = None,
    *,
    case_ids: tuple[str, ...] = (),
    tags: tuple[str, ...] = (),
    model: str | None = None,
) -> EvalReport:
    """Run genuine conversations; real providers require an explicit configured switch."""
    cases = select_cases(load_cases(golden_dir), case_ids, tags)
    if model is not None and price_for(model)[1].provider != provider:
        msg = "Model price provider must match the explicitly selected provider"
        raise ValidationError(msg)
    results = [run_case(case, provider, model) for case in cases]
    report = EvalReport(
        id=new_id(),
        provider=provider,
        model=model
        or {
            "fake": "fake-script",
            "openai": "gpt-4.1-mini",
            "anthropic": "claude-haiku-4-5-20251001",
        }[provider],
        suite_digest=digest([case.model_dump(mode="json") for case in cases]),
        created_at=utcnow(),
        passed=sum(result.passed for result in results),
        total=len(results),
        cases=results,
        total_tokens=sum(result.tokens for result in results),
        total_cost_usd=sum((result.cost_usd for result in results), start=Decimal(0)),
        total_latency_ms=sum(result.latency_ms or 0 for result in results)
        if all(result.latency_ms is not None for result in results)
        else None,
    )
    return save_evaluation(db, report)
