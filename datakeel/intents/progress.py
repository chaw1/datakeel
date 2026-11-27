# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Planner progress vocabulary and synchronous consumption of the staged pipeline."""

from collections.abc import Generator
from typing import Literal

from datakeel.core.intent_models import IntentResult
from datakeel.intents.drafts import DraftStep, IntentDraft
from datakeel.intents.resolve import Resolver

PlannerStage = Literal["context", "parse", "resolve", "validate", "plan", "ready"]
READ_LIMIT = 3


def finish_progress(
    stages: Generator[PlannerStage, None, IntentResult | None],
) -> IntentResult | None:
    """Consume progress for existing nonstreaming callers, retaining the final result."""
    while True:
        try:
            next(stages)
        except StopIteration as finished:
            return finished.value


def answer_reads(
    resolver: Resolver, draft: IntentDraft, reads: list[DraftStep], request: str
) -> IntentResult:
    """Answer each registered read in the sentence up to the existing three-read bound."""
    results = [resolver.answer(draft, step, request) for step in reads[:READ_LIMIT]]
    first = next((item for item in results if item.kind == "answer"), results[0])
    if len(results) == 1:
        return first
    text = " ".join(item.text for item in results)
    return first.model_copy(update={"text": text})
