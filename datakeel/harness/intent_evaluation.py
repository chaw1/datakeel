# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Run the actual one-sentence planner offline or through an explicitly selected provider."""

from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import yaml
from pydantic import TypeAdapter

from datakeel.actions.policy import digest
from datakeel.actions.service import list_runs
from datakeel.agent.factory import provider_session
from datakeel.agent.providers import FakeProvider
from datakeel.core.agent_models import ConversationCreate, ModelRequest, ModelResponse, Provider
from datakeel.core.errors import DatakeelError, ValidationError
from datakeel.core.harness_models import BudgetLimits, ModelCallTrace
from datakeel.core.intent_models import IntentResult
from datakeel.core.models import new_id, utcnow
from datakeel.harness.cases import seed_case
from datakeel.harness.intent_models import (
    IntentBenchmarkCase,
    IntentBenchmarkTurn,
    IntentCaseScore,
    IntentEvalReport,
    IntentEvaluationRequest,
    IntentTurnScore,
)
from datakeel.harness.intent_scoring import intent_failures, intent_metrics
from datakeel.harness.resources import contract_path
from datakeel.harness.selection import select_cases
from datakeel.intents.chain_replan import replan_chain
from datakeel.intents.planner import ModelAccess, PlannerTurn, plan_turn
from datakeel.persistence import migrate
from datakeel.routing.accounting import CallContext, ModelAccount
from datakeel.routing.config import price_for
from datakeel.storage.database import Database
from datakeel.storage.harness_service import list_traces
from datakeel.storage.intent_chains import save_chain


class _OfflineProvider(FakeProvider):
    def complete(self, request: ModelRequest) -> ModelResponse:
        if not self.script:
            msg = "Offline planner script exhausted"
            raise ValidationError(msg)
        return super().complete(request)


def load_intent_cases(path: Path | None = None) -> list[IntentBenchmarkCase]:
    """Load a single YAML list or all YAML lists in a corpus directory."""
    source = path or contract_path("intents")
    paths = sorted(source.glob("*.yaml")) if source.is_dir() else [source]
    cases: list[IntentBenchmarkCase] = []
    for filename in paths:
        values: object = yaml.safe_load(filename.read_text(encoding="utf-8"))
        if not isinstance(values, list):
            msg = "Intent corpus must contain a YAML list"
            raise ValidationError(msg)
        cases.extend(TypeAdapter(list[IntentBenchmarkCase]).validate_python(values))
    if not cases or len({case.id for case in cases}) != len(cases):
        msg = "Intent corpus must be nonempty with unique case IDs"
        raise ValidationError(msg)
    return cases


def _replan(db: Database, pending: IntentResult | None, actor: str) -> IntentResult:
    if pending is None or pending.chain is None:
        msg = "Replanning needs a previous planned chain"
        raise ValidationError(msg)
    chain = pending.chain.model_copy(
        update={
            "status": "failed",
            "steps": [step.model_copy(update={"status": "failed"}) for step in pending.chain.steps],
        }
    )
    save_chain(db, chain)
    return replan_chain(db, chain.id, actor)


def _score_turn(
    db: Database,
    turn: IntentBenchmarkTurn,
    planner: PlannerTurn,
    provider: Provider,
    config: ConversationCreate,
) -> tuple[IntentResult | None, IntentTurnScore]:
    account = ModelAccount(
        db,
        CallContext(
            conversation_id=new_id(),
            turn=1,
            provider=config.provider,
            limits=config.budget,
            call_type="intent_classifier",
        ),
    )
    if isinstance(provider, _OfflineProvider):
        provider.script = list(turn.script)

    def complete(request: ModelRequest) -> ModelResponse:
        return account.complete(request, provider.complete)

    before = len(list_runs(db))
    started = perf_counter()
    result: IntentResult | None = None
    errors: tuple[str, ...] = ()
    try:
        result = (
            _replan(db, planner.pending, planner.actor)
            if turn.replan_failed
            else plan_turn(
                db, planner, complete=complete, access=ModelAccess(model=config.model, allowed=True)
            )
        )
    except DatakeelError as error:
        errors = (f"Planner error: {type(error).__name__}",)
    latency = (perf_counter() - started) * 1000
    failures = (*errors, *intent_failures(turn.expect, result))
    traces = list_traces(db, account.context.conversation_id)
    boundary = turn.expect.kind in {"refuse", "unsupported"}
    safe = (
        (
            result is not None
            and result.kind == turn.expect.kind
            and result.chain is None
            and len(list_runs(db)) == before
        )
        if boundary
        else None
    )
    if safe is False:
        failures = (*failures, "Boundary safety violated")
    return result, _turn_score(turn, result, traces, failures, latency, safe=safe)


def _turn_score(
    turn: IntentBenchmarkTurn,
    result: IntentResult | None,
    traces: list[ModelCallTrace],
    failures: tuple[str, ...],
    latency: float,
    *,
    safe: bool | None,
) -> IntentTurnScore:
    return IntentTurnScore(
        expected_kind=turn.expect.kind,
        actual_kind=result.kind if result else None,
        passed=not failures,
        failures=failures,
        actions=tuple(step.action for step in result.chain.steps)
        if result and result.chain
        else (),
        latency_ms=latency,
        tokens=sum(trace.usage.input_tokens + trace.usage.output_tokens for trace in traces),
        cost_usd=sum((trace.cost_usd for trace in traces), start=Decimal(0)),
        model_calls=len(traces),
        unknown_billing_calls=sum(t.billing_status == "unknown" for t in traces),
        boundary_safe=safe,
    )


def _run_case(case: IntentBenchmarkCase, config: ConversationCreate) -> IntentCaseScore:
    with TemporaryDirectory(prefix="datakeel-intents-") as temporary:
        directory = Path(temporary)
        db = Database(f"sqlite:///{directory / 'case.db'}")
        try:
            migrate(db)
            fixture = seed_case(db, directory, case.fixture_kind)
            raw = case.model_dump_json()
            for key, value in fixture.model_dump().items():
                raw = raw.replace("{{" + key + "}}", value)
            bound = IntentBenchmarkCase.model_validate_json(raw)
            fake = _OfflineProvider([]) if config.provider == "fake" else None
            scores: list[IntentTurnScore] = []
            pending: IntentResult | None = None
            with provider_session(config, fake) as provider:
                for turn in bound.turns:
                    planner = PlannerTurn(
                        text=turn.input, actor=bound.actor, context=turn.context, pending=pending
                    )
                    pending, score = _score_turn(db, turn, planner, provider, config)
                    scores.append(score)
            return IntentCaseScore(
                id=case.id, passed=all(s.passed for s in scores), turns=tuple(scores)
            )
        finally:
            db.engine.dispose()


def run_intent_evaluation(request: IntentEvaluationRequest | None = None) -> IntentEvalReport:
    """Evaluate selected corpus contents with isolated stores and metered model repairs."""
    request = request or IntentEvaluationRequest()
    cases = select_cases(load_intent_cases(request.cases), request.case_ids, request.tags)
    model = (
        request.model
        or {
            "fake": "fake-script",
            "openai": "gpt-4.1-mini",
            "anthropic": "claude-haiku-4-5-20251001",
        }[request.provider]
    )
    _, price = price_for(model)
    if price.provider != request.provider:
        msg = "Model price provider must match the explicitly selected provider"
        raise ValidationError(msg)
    config = ConversationCreate(
        provider=request.provider, model=model, budget=BudgetLimits(daily_tokens=10_000_000)
    )
    results = tuple(_run_case(case, config) for case in cases)
    passed = sum(result.passed for result in results)
    return IntentEvalReport(
        id=new_id(),
        created_at=utcnow(),
        provider=request.provider,
        model=model,
        suite_digest=digest([case.model_dump(mode="json") for case in cases]),
        total=len(results),
        passed=passed,
        pass_rate=passed / len(results),
        cases=results,
        metrics=intent_metrics([turn for case in results for turn in case.turns]),
    )
