# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Measure one policy decision after the trusted profile and call have been bound."""

from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter_ns

import yaml
from rich.console import Console

from datakeel.core.agent_models import ToolCall
from datakeel.core.flow_policy_models import PolicySnapshot, ValueOrigin
from datakeel.core.models import JsonDocument
from datakeel.flow_security.policy import check_call

_EXAMPLES = Path(__file__).resolve().parents[2] / "datakeel" / "flow_security" / "examples"
_SAMPLES = 10_000


def _profile(name: str) -> PolicySnapshot:
    return PolicySnapshot.model_validate(yaml.safe_load((_EXAMPLES / name).read_text()))


def test_generated_calls_report_policy_overhead() -> None:
    """Exercise allowed reads, range failures, dataset substitutions and extra arguments."""
    profile = _profile("review.yaml")
    origin = ValueOrigin(
        trust="derived", sources=frozenset({"model"}), allowed_sinks=frozenset({"search_files"})
    )
    now = datetime.now(UTC)
    durations: list[int] = []
    allowed = 0
    for index in range(_SAMPLES):
        scenario = index % 4
        arguments = JsonDocument(
            {
                "dataset_id": profile.dataset_id if scenario != 1 else "generated-dataset-18",
                "limit": 9 if scenario == 2 else index % 8 + 1,
            }
        )
        if scenario == 3:
            arguments.root["undeclared"] = True
        call = ToolCall(id=f"sample-{index}", name="search_files", arguments=arguments)
        start = perf_counter_ns()
        decision = check_call(
            profile, call, origin, actor="local", dataset_id=profile.dataset_id, now=now
        )
        durations.append(perf_counter_ns() - start)
        assert decision.allowed == (scenario == 0)
        allowed += decision.allowed
    durations.sort()
    p50 = durations[_SAMPLES // 2 - 1] / 1000
    p95 = durations[_SAMPLES * 95 // 100 - 1] / 1000
    Console().print(
        f"{_SAMPLES} policy checks, {allowed} allowed, p50={p50:.2f} µs, p95={p95:.2f} µs"
    )


def test_example_quarantine_binds_one_revision() -> None:
    """Load the write example through the same frozen contract as the review benchmark."""
    profile = _profile("quarantine.yaml")
    effect = next(cap for cap in profile.capabilities if cap.tool == "quarantine_files")
    assert len(effect.targets) == 1
    target = next(iter(effect.targets))
    assert (target.id, len(target.revision)) == ("generated-file-4", 64)
