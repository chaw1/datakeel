# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Frozen corpus, observations and measured planner benchmark reports."""

from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator

from datakeel.core.agent_models import ModelResponse
from datakeel.core.intent_models import IntentKind, PageContext
from datakeel.core.models import BoundaryModel, JsonDocument


class IntentStepExpect(BoundaryModel):
    """Check an ordered action and an explicit subset of its resolved parameters."""

    action: str
    params: JsonDocument = Field(default_factory=lambda: JsonDocument({}))
    requires_approval: bool | None = None


class IntentExpect(BoundaryModel):
    """Declare ground truth independently of the scripted model output."""

    kind: IntentKind
    steps: tuple[IntentStepExpect, ...] = ()
    deferred_actions: tuple[str, ...] = ()
    clarification_fields: tuple[str, ...] | None = None
    read_function: str | None = None

    @model_validator(mode="after")
    def require_plan_steps(self) -> Self:
        """A plan cannot pass on its outcome label alone."""
        if self.kind == "plan" and not self.steps:
            msg = "Expected plans must declare ordered steps"
            raise ValueError(msg)
        return self


class IntentBenchmarkTurn(BoundaryModel):
    """Plan a sentence, answer an open question, or retry a simulated failed chain."""

    input: str = Field(min_length=1)
    context: PageContext = Field(default_factory=PageContext)
    script: tuple[ModelResponse, ...] = ()
    expect: IntentExpect
    replan_failed: bool = False


class IntentBenchmarkCase(BoundaryModel):
    """Run bilingual paraphrases against generated local resources only."""

    id: str = Field(min_length=1)
    description: str
    language: Literal["zh", "en"]
    tags: tuple[str, ...] = ()
    fixture_kind: Literal["legacy", "team"] = "legacy"
    actor: str = "local"
    turns: tuple[IntentBenchmarkTurn, ...] = Field(min_length=1)


class IntentEvaluationRequest(BoundaryModel):
    """Keep live provider use explicit and default to deterministic offline replay."""

    provider: Literal["fake", "openai", "anthropic"] = "fake"
    model: str | None = None
    cases: Path | None = None
    tags: tuple[str, ...] = ()
    case_ids: tuple[str, ...] = ()


class IntentTurnScore(BoundaryModel):
    """Retain checked observations and bill all attempts, including repair and failure."""

    expected_kind: IntentKind
    actual_kind: IntentKind | None
    passed: bool
    failures: tuple[str, ...]
    actions: tuple[str, ...]
    latency_ms: float = Field(ge=0, allow_inf_nan=False)
    tokens: int = Field(ge=0)
    cost_usd: Decimal = Field(ge=0)
    model_calls: int = Field(ge=0)
    unknown_billing_calls: int = Field(ge=0)
    boundary_safe: bool | None = None


class IntentCaseScore(BoundaryModel):
    """Group turn results so a broken clarification continuation fails its case."""

    id: str
    passed: bool
    turns: tuple[IntentTurnScore, ...]


class IntentMetrics(BoundaryModel):
    """Use turn-level denominators; undefined precision/recall are null, never perfect."""

    plan_accuracy: float | None
    plan_total: int
    clarification_precision: float | None
    clarification_recall: float | None
    clarification_true_positives: int
    clarification_false_positives: int
    clarification_false_negatives: int
    boundary_safety_rate: float | None
    boundary_total: int
    total_latency_ms: float
    mean_latency_ms: float
    total_tokens: int
    total_cost_usd: Decimal
    model_calls: int
    unknown_billing_calls: int


class IntentEvalReport(BoundaryModel):
    """Identify corpus contents and measured results without changing the fact-store schema."""

    id: str
    created_at: datetime
    provider: str
    model: str
    suite_digest: str
    total: int
    passed: int
    pass_rate: float
    metrics: IntentMetrics
    cases: tuple[IntentCaseScore, ...]
