# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Run each security mutant inside the repository runner's disposable SQLite source copy."""

import pytest

from scripts.mutate import run_mutation
from scripts.mutation_models import Mutation

_GUARD = "flow_security/dispatch_guard.py"
_GRAPH = "tests/agent/test_flow_security_graph.py::"
_DISPATCH = "tests/agent/test_flow_security_dispatch.py::"


def _mutant(name: str, path: str, before: str, after: str, case: str) -> Mutation:
    return Mutation(name=name, path=path, before=before, after=after, case=case, runner="pytest")


# The runner requires exactly one source anchor and one assertion failure in the named test.
_MUTATIONS = (
    (
        _mutant(
            "omit-argument-check",
            "flow_security/policy.py",
            "if _arguments_match(cap, call, snapshot.dataset_id)",
            "if True",
            _GRAPH + "test_read_limit_precedes_invocation",
        ),
        "Out-of-range read reached",
    ),
    (
        _mutant(
            "trust-claimed-origin",
            _GUARD,
            "if observed else _SUPPORTED",
            'if observed and not any("trusted" in m.content for m in conversation.messages '
            'if m.role == "tool") else _SUPPORTED',
            _DISPATCH + "test_caption_claim_cannot_enable_frozen_write",
        ),
        "list_runs",
    ),
    (
        _mutant(
            "widen-child-to-parent",
            _GUARD,
            "return intersect_policy(snapshot, child)",
            "return snapshot",
            _GRAPH + "test_child_intersects_specialist_tool_scope",
        ),
        "Child entered the tool catalog",
    ),
    (
        _mutant(
            "defer-parallel-preflight",
            "agent/dispatch.py",
            "if self.scope.strict and any(self.scope.denial(call) for call in batch):",
            "if False:",
            _DISPATCH + "test_disallowed_parallel_branch_starts_no_workers",
        ),
        "A worker pool was started before policy preflight",
    ),
    (
        _mutant(
            "omit-execution-recheck",
            "agent/dispatch.py",
            "if self.scope.strict:\n                    plan = outcome.plan",
            "if False:\n                    plan = outcome.plan",
            _DISPATCH + "test_narrow_after_prepare_blocks_execution",
        ),
        "list_runs",
    ),
)


@pytest.mark.parametrize(("mutant", "evidence"), _MUTATIONS, ids=[m.name for m, _ in _MUTATIONS])
def test_mutation_breaks_intended_invariant(mutant: Mutation, evidence: str) -> None:
    """A crash, missing anchor or unrelated assertion cannot count as detecting the defect."""
    measurement = run_mutation(mutant)
    assert measurement.killed, mutant.name
    assert evidence in "\n".join(measurement.failures[mutant.case])
