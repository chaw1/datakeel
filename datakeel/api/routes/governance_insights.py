# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Read redacted execution facts and replay finite governance experiments in memory."""

from collections.abc import Callable, Coroutine
from datetime import timedelta
from decimal import Decimal
from typing import Annotated, Literal, Self, override

from fastapi import APIRouter, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import Field
from pydantic import ValidationError as ModelValidationError

from datakeel.api import identity_access
from datakeel.api.dependencies import DatabaseDependency
from datakeel.core.agent_models import ToolCall
from datakeel.core.errors import AuthorizationError, NotFoundError, ValidationError
from datakeel.core.flow_policy_models import (
    PolicyDecision,
    PolicySnapshot,
    Reason,
    Trust,
    ValueOrigin,
)
from datakeel.core.models import BoundaryModel, utcnow
from datakeel.core.routing_calibration_models import (
    CalibrationObservation,
    EvaluationReport,
    FeatureSignal,
    Probability,
    ReplayInput,
    RoutingContext,
    TierReplay,
    TierSpec,
)
from datakeel.flow_security.policy import check_call, intersect_policy
from datakeel.harness.otel_spans import SpanEvent, SpanRef, TraceSpan, safe_id
from datakeel.harness.routing_calibration import fit_isotonic
from datakeel.harness.routing_calibration_eval import evaluate_conformal
from datakeel.harness.routing_conformal import fit_conformal
from datakeel.harness.trace_tree import execution_spans
from datakeel.harness.trace_tree_facts import TraceGroup, load_groups
from datakeel.storage.conversation_authorization import REPLAN_DENIAL_AUDIT_ID
from datakeel.storage.conversation_store import list_all
from datakeel.storage.database import Database
from datakeel.storage.identity_sessions import session_actor, session_actors


class _ContentFreeRoute(APIRoute):
    @override
    def get_route_handler(self) -> Callable[[Request], Coroutine[object, object, Response]]:
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await handler(request)
            except (RequestValidationError, ModelValidationError):
                # Both FastAPI request errors and invalid stored facts can include raw input.
                msg = "Invalid governance request or observation"
                raise ValidationError(msg) from None

        return handle


router = APIRouter(prefix="/api/harness", tags=["harness"], route_class=_ContentFreeRoute)
_POLICY_PATH = "/flow-policy/preview"
_CALIBRATION_PATH = "/routing/calibrate-preview"
# Classify these two computations in the same closed registry as other read-only POSTs.
identity_access.READ_OR_CONTROLLED_ROUTES |= {
    ("POST", router.prefix + _POLICY_PATH),
    ("POST", router.prefix + _CALIBRATION_PATH),
}


class SpanBilling(BoundaryModel):
    """Project a single settled call, retaining exact nanos beyond JavaScript integer precision."""

    status: Literal["actual", "unknown"]
    cost_nanos: str = Field(pattern=r"^[0-9]+$")
    accounted_tokens: int = Field(ge=0)


class TraceActivity(BoundaryModel):
    """Expose only a closed event category, a public label and a hashed correlation ID."""

    name: Literal["datakeel.tool.started", "datakeel.audit"]
    label: str
    correlation_id: str


class PublicSpan(BoundaryModel):
    """Represent parent and link edges between content-free observation records."""

    id: str
    parent_id: str | None
    correlation_id: str
    links: tuple[str, ...]
    kind: Literal["root", "agent", "tool", "model"]
    name: str
    status: Literal["ok", "error", "incomplete", "observed"]
    duration_ms: float
    billing: SpanBilling | None = Field(default=None, exclude_if=lambda value: value is None)
    events: tuple[TraceActivity, ...] = Field(default=(), exclude_if=lambda value: not value)


class ExecutionTree(BoundaryModel):
    """Retain every scoped accounting root, including legacy cross-trace links."""

    spans: tuple[PublicSpan, ...]


def _node_id(ref: SpanRef) -> str:
    # Span IDs are scoped to a trace; external links need both OTLP identifiers.
    context = ref.context()
    return f"{context.trace_id:032x}/{context.span_id:016x}"


def _activity(event: SpanEvent) -> TraceActivity:
    attributes = event.attributes
    if event.name == "datakeel.tool.started":
        return TraceActivity(
            name="datakeel.tool.started",
            label=str(attributes["datakeel.tool.name"]),
            correlation_id=str(attributes["datakeel.tool_invocation.id"]),
        )
    return TraceActivity(
        name="datakeel.audit",
        label=str(attributes["datakeel.audit.kind"]),
        correlation_id=str(attributes["datakeel.audit.id"]),
    )


def _public_span(span: TraceSpan) -> PublicSpan:
    attrs, kind = span.attributes, span.ref.kind
    name = span.name
    status: Literal["ok", "error", "incomplete", "observed"] = "error" if span.error else "ok"
    billing = None
    if kind == "model":
        billing = SpanBilling.model_validate(
            {
                "status": attrs["datakeel.billing_status"],
                "cost_nanos": str(attrs["datakeel.cost_nanos"]),
                "accounted_tokens": attrs["datakeel.accounted_tokens"],
            }
        )
        name = str(attrs["gen_ai.request.model"])
    elif kind == "tool":
        name = str(attrs["datakeel.tool.name"])
    else:
        if kind == "agent":
            name = str(attrs["datakeel.agent.name"])
        status = (
            "incomplete"
            if any(e.name == "datakeel.tool.started" for e in span.events)
            else "observed"
        )
    return PublicSpan(
        id=_node_id(span.ref),
        parent_id=_node_id(span.parent) if span.parent else None,
        correlation_id=safe_id(span.ref.id),
        links=tuple(_node_id(link) for link in span.links),
        kind=kind,
        name=name,
        status=status,
        duration_ms=(span.end - span.start) / 1_000_000,
        billing=billing,
        events=tuple(_activity(event) for event in span.events),
    )


def _session_ids(groups: tuple[TraceGroup, ...]) -> set[str]:
    # Accounting ownership alone cannot establish the actor behind a legacy linked model.
    sessions: set[str] = set()
    for group in groups:
        sessions.add(group.id)
        for agent in (*group.agents, *group.linked_agents):
            sessions.update((agent.id, agent.root_id))
        sessions.update(
            model.conversation_id
            for model in group.models
            if model.call_type in {"conversation", "intent_classifier"}
        )
    return sessions


def _require_conversation(db: Database, conversation_id: str) -> None:
    # The transcript retrieval API takes a row lock. Stay read-only even for idle sessions.
    if not any(item.id == conversation_id for item in list_all(db, root_id=conversation_id)):
        msg = "Conversation not found"
        raise NotFoundError(msg)


@router.get("/trace-tree/{conversation_id}")
def trace_tree(conversation_id: str, db: DatabaseDependency, request: Request) -> ExecutionTree:
    """Serve an owner's scoped tree or an empty forest for an idle, existing conversation."""
    if conversation_id == REPLAN_DENIAL_AUDIT_ID:
        msg = "Conversation not found"
        raise NotFoundError(msg)
    actor = identity_access.http_actor(request)
    if session_actor(db, conversation_id) != actor:
        _require_conversation(db, conversation_id)
        msg = "Runtime session belongs to another actor"
        raise AuthorizationError(msg)
    groups = load_groups(db, conversation_id)
    if not any(agent.id == conversation_id for group in groups for agent in group.agents):
        _require_conversation(db, conversation_id)
    owners = session_actors(db, sorted(_session_ids(groups)))
    if any(owner != actor for owner in owners.values()):
        msg = "Runtime session belongs to another actor"
        raise AuthorizationError(msg)
    return ExecutionTree(spans=tuple(_public_span(s) for g in groups for s in execution_spans(g)))


class PolicyPreviewInput(BoundaryModel):
    """Declare a hypothetical task, its proposed call and an optional policy meet."""

    snapshot: PolicySnapshot
    call: ToolCall
    origin: ValueOrigin
    proposal: PolicySnapshot | None = None


class DecisionView(BoundaryModel):
    """Materialize the domain decision's derived permission bit on the wire."""

    allowed: bool
    reason: Reason

    @classmethod
    def from_decision(cls, decision: PolicyDecision) -> Self:
        """Keep the permission bit and its stable reason in agreement."""
        return cls(allowed=decision.allowed, reason=decision.reason)


class CapabilitySummary(BoundaryModel):
    """Summarize permitted tools and constraints without echoing argument values."""

    tools: tuple[str, ...]
    argument_rules: int
    origins: tuple[Trust, ...]
    targets: int

    @classmethod
    def from_snapshot(cls, policy: PolicySnapshot) -> Self:
        """Summarize the same complete finite capabilities used by the checker."""
        return cls(
            tools=tuple(cap.tool for cap in policy.capabilities),
            argument_rules=sum(len(cap.arguments) for cap in policy.capabilities),
            origins=tuple(
                sorted({origin for cap in policy.capabilities for origin in cap.origins})
            ),
            targets=sum(len(cap.targets) for cap in policy.capabilities),
        )


class PolicyPreview(BoundaryModel):
    """Compare the supplied policy with its intersection at the same instant."""

    decision: DecisionView
    before_decision: DecisionView
    before: CapabilitySummary
    after: CapabilitySummary


@router.post(_POLICY_PATH)
def preview_policy(body: PolicyPreviewInput, request: Request) -> PolicyPreview:
    """Check an example against the request actor without dispatch, persistence or approval."""
    snapshot = body.snapshot
    final = intersect_policy(snapshot, body.proposal) if body.proposal else snapshot
    actor, now = identity_access.http_actor(request), utcnow()

    def decide(policy: PolicySnapshot) -> DecisionView:
        return DecisionView.from_decision(
            check_call(
                policy, body.call, body.origin, actor=actor, dataset_id=snapshot.dataset_id, now=now
            )
        )

    before = decide(snapshot)
    return PolicyPreview(
        decision=decide(final) if body.proposal else before,
        before_decision=before,
        before=CapabilitySummary.from_snapshot(snapshot),
        after=CapabilitySummary.from_snapshot(final),
    )


type Label = Annotated[str, Field(min_length=1, max_length=128)]
type Draws = Annotated[tuple[Label, ...], Field(min_length=1, max_length=64)]
type BatchCost = Annotated[
    Decimal, Field(ge=0, allow_inf_nan=False, max_digits=18, decimal_places=9)
]


class RoutingSample(BoundaryModel):
    """Supply one independent labeled family with paired offline point predictions and draws."""

    family: Label
    truth: Label
    score: Probability
    cheap_prediction: Label
    strong_prediction: Label
    cheap_samples: Draws
    strong_samples: Draws


type Split = Annotated[tuple[RoutingSample, ...], Field(min_length=1, max_length=512)]


class CalibrationInput(BoundaryModel):
    """Freeze a bounded label space, split, risk budget and per-tier batch prices."""

    vocabulary: Draws
    calibration: Split
    evaluation: Split
    alpha: Decimal = Field(gt=0, lt=1, max_digits=9, decimal_places=8, allow_inf_nan=False)
    cheap_cost: BatchCost
    strong_cost: BatchCost

    def observation(self, sample: RoutingSample, context: RoutingContext) -> CalibrationObservation:
        """Use the recorded draws and cost of a whole batch at each reached tier."""
        cheap = TierReplay(
            prediction=sample.cheap_prediction,
            samples=sample.cheap_samples,
            signal=FeatureSignal(score=sample.score),
            cost=self.cheap_cost,
        )
        strong = TierReplay(
            prediction=sample.strong_prediction,
            samples=sample.strong_samples,
            cost=self.strong_cost,
        )
        return CalibrationObservation(
            family=sample.family,
            truth=sample.truth,
            replay=ReplayInput(context=context, tiers=(cheap, strong)),
        )


class CalibrationPreview(BoundaryModel):
    """Expose inclusive PAVA block endpoints and metrics measured on held-out families."""

    endpoints: tuple[Probability, ...]
    rates: tuple[Probability, ...]
    metrics: EvaluationReport


@router.post(_CALIBRATION_PATH)
def calibrate_preview(body: CalibrationInput) -> CalibrationPreview:
    """Fit and score the two-tier singleton cascade without constructing any provider."""
    families = [item.family for item in (*body.calibration, *body.evaluation)]
    if len(families) != len(set(families)):
        msg = "Calibration and evaluation require one independent observation per family"
        raise ValidationError(msg)
    first = body.calibration[0]
    context = RoutingContext(
        revision="preview-v1",
        vocabulary=body.vocabulary,
        tiers=(
            TierSpec(model="cheap", draws=len(first.cheap_samples)),
            TierSpec(model="strong", draws=len(first.strong_samples)),
        ),
    )
    fit = [body.observation(item, context) for item in body.calibration]
    held_out = [body.observation(item, context) for item in body.evaluation]
    now = utcnow()
    expires = now + timedelta(seconds=1)
    table = fit_isotonic(fit, expires_at=expires)
    cascade = fit_conformal(fit, alpha=body.alpha, expires_at=expires)
    metrics = evaluate_conformal(cascade, held_out, as_of=now, error_table=table)
    return CalibrationPreview(endpoints=table.endpoints, rates=table.rates, metrics=metrics)
