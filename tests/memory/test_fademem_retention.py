# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Deterministic conflict, question-use and temporal retention regressions."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from datakeel.core.agent_models import ConversationCreate
from datakeel.core.memory_models import MemoryCreate, MemoryPolicy, MemoryUpdate, MemoryUseScope
from datakeel.dataset_store.dataset_service import DatasetInput, create_dataset
from datakeel.memory.conflict_veto import FactSlots, conflict_reason
from datakeel.memory.consolidation import consolidate, consolidate_with_report
from datakeel.memory.retention import RetentionLevel, RetentionState
from datakeel.memory.retrieval import current_strength, refreshed, reinforced
from datakeel.memory.service import (
    create_memory,
    delete_memory,
    get_memory,
    list_memories,
    reinforce_memories,
    select_memories,
    update_memory,
)
from datakeel.storage.conversation_store import create
from tests.memory.helpers import NOW, entry

if TYPE_CHECKING:
    from datakeel.storage.database import Database


_POLICY_EN = (
    "For the monthly audit export, the verified regional dataset quality policy "
    "requires operators to {} the complete billing report."
)
_POLICY_ZH = (
    "当前华东地区月度审核通过的账单数据提取规范要求{}所有退款明细"
    "并在核对后的汇总报表中向数据负责人说明。"
)
_EPHEMERAL = RetentionLevel.EPHEMERAL
_STANDARD = RetentionLevel.STANDARD
_DURABLE = RetentionLevel.DURABLE


def _jaccard(left: str, right: str) -> float:
    """Independently check that the strings clear the old bigram merge threshold."""
    first, second = ({s[i : i + 2] for i in range(len(s) - 1)} for s in (left, right))
    return len(first & second) / len(first | second)


def _question(number: int, root: str = "conversation") -> MemoryUseScope:
    return MemoryUseScope(root_conversation_id=root, user_message_number=number)


@pytest.mark.parametrize(
    ("template", "left", "right", "reason"),
    [
        (_POLICY_EN, "enable", "disable", "polarity"),
        (_POLICY_EN, "publish", "not publish", "polarity"),
        (_POLICY_EN, "publish", "never publish", "polarity"),
        (_POLICY_EN, "retain 50 positive rows in", "retain 50 negative rows in", "polarity"),
        (_POLICY_ZH, "含", "不含", "polarity"),
        (_POLICY_ZH, "仅收录阳性样本的", "仅收录阴性样本的", "polarity"),
        (_POLICY_ZH, "允许导出", "禁止导出", "polarity"),
        (_POLICY_EN, "retain 30 days of", "retain 90 days of", "numeric"),
        (_POLICY_EN, "apply a minimum of 30 to", "apply a maximum of 30 to", "numeric"),
        (_POLICY_EN, "use >= 0.5 for", "use <= 0.5 for", "numeric"),
        (_POLICY_EN, "wait 15s for", "wait 15h for", "numeric"),
        (
            _POLICY_EN,
            "set retries 5 and timeout 10 for",
            "set timeout 5 and retries 10 for",
            "numeric",
        ),
        (_POLICY_ZH, "保留至少十五天的", "保留至多十五天的", "numeric"),
        (_POLICY_ZH, "保留 30 天的", "保留 60 天的", "numeric"),
        (
            _POLICY_EN,
            "enable logs and disable alerts for",
            "disable logs and enable alerts for",
            "polarity",
        ),
        (
            _POLICY_EN,
            "retain 30 logs and 90 alerts in",
            "retain 90 logs and 30 alerts in",
            "numeric",
        ),
    ],
)
def test_near_identical_conflicts_keep_independent_ids(
    template: str, left: str, right: str, reason: str
) -> None:
    """A high lexical score cannot attach either opposite fact as the other's provenance."""
    first, second = entry("a", template.format(left)), entry("b", template.format(right))
    assert _jaccard(first.content, second.content) >= 0.8
    assert conflict_reason(first, second) == conflict_reason(second, first) == reason
    policy = MemoryPolicy(max_entries=1)
    report = consolidate_with_report([first, second], NOW, policy)
    assert list(report.entries) == consolidate([second, first], NOW, policy)
    assert [item.id for item in report.entries] == ["a", "b"]
    assert all(item.source_memory_ids == [] for item in report.entries)
    assert [(c.left_id, c.right_id, c.reason) for c in report.conflicts] == [("a", "b", reason)]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("subject", "another regional finance dataset"),
        ("predicate", "publish"),
        ("value", "deny"),
        ("value", "ALLOW"),
        ("time_validity", "summer"),
        ("polarity", "negative"),
        ("scope", "global"),
    ],
)
def test_explicit_slots_override_lexical_similarity(field: str, value: str) -> None:
    """All six declared slots can independently prevent factual information loss."""
    base = FactSlots(
        subject="generated regional finance dataset",
        predicate="export",
        value="allow",
        time_validity="winter",
        polarity="positive",
        scope="local",
    )
    changed = base.model_copy(update={field: value})
    first, second = entry("a", base.model_dump_json()), entry("b", changed.model_dump_json())
    assert _jaccard(first.content, second.content) >= 0.8
    assert conflict_reason(first, second) == f"slot:{field}"
    result = consolidate([first, second], NOW, MemoryPolicy(max_entries=1))
    assert all(not item.source_memory_ids for item in result)


def test_explicitly_corrected_preference_replaces_stale_prompt_without_reinforcement(
    db: Database,
) -> None:
    """Editing a preference keeps its identity and removes the old wording from recall."""
    original = create_memory(
        db, MemoryCreate(content=_POLICY_EN.format("enable")), clock=lambda: NOW
    )
    later = NOW + timedelta(days=14)
    replacement = _POLICY_EN.format("disable")
    updated = update_memory(db, original.id, MemoryUpdate(content=replacement), clock=lambda: later)
    selection = select_memories(db, "billing report", clock=lambda: later)
    assert selection.entries == [updated]
    assert replacement in selection.text
    assert original.content not in selection.text
    assert updated.id == original.id
    assert updated.strength == original.strength
    assert updated.current_strength == 0.5
    assert updated.reinforced_at == original.reinforced_at


def test_hard_deletion_after_conflict_preserves_other_fact_in_storage(db: Database) -> None:
    """The normal transactional merge and its replay key never bind a vetoed fact to a peer."""
    policy = MemoryPolicy(max_entries=1)
    requests = [MemoryCreate(content=_POLICY_ZH.format(verb)) for verb in ("允许导出", "禁止导出")]
    first, second = [
        create_memory(db, request, policy=policy, clock=lambda: NOW) for request in requests
    ]
    assert first.id != second.id
    assert create_memory(db, requests[0], policy=policy, clock=lambda: NOW).id == first.id
    assert delete_memory(db, first.id, clock=lambda: NOW).deleted_ids == [first.id]
    remaining = get_memory(db, second.id, clock=lambda: NOW)
    assert remaining.content == requests[1].content
    assert remaining.source_memory_ids == []


def test_class_transitions_materialize_the_old_segment_without_discontinuity() -> None:
    """Three different half-lives apply only to their own consecutive segments."""
    state = RetentionState.from_entry(entry("a"), _EPHEMERAL, NOW)
    day3, day17 = NOW + timedelta(days=3), NOW + timedelta(days=17)
    standard = state.transition(_STANDARD, day3)
    assert standard.strength == state.strength_at(day3) == pytest.approx(0.5)
    durable = standard.transition(_DURABLE, day17)
    assert durable.strength == standard.strength_at(day17) == pytest.approx(0.25)
    assert durable.strength_at(day17 + timedelta(days=60)) == pytest.approx(0.125)
    assert RetentionState.model_validate_json(durable.model_dump_json()) == durable


def test_initial_enrollment_retains_elapsed_legacy_decay_and_honors_custom_policy() -> None:
    """A newly declared durable class cannot rewrite the entry's pre-enrollment history."""
    old = entry("legacy").model_copy(update={"strength": 2})
    day7 = NOW + timedelta(days=7)
    state = RetentionState.from_entry(old, _DURABLE, day7, policy=MemoryPolicy(half_life_days=7))
    assert state.anchored_at == day7
    assert state.strength == 1
    assert state.strength_at(day7 + timedelta(days=60)) == 0.5


def test_clock_rollback_cannot_move_the_anchor_or_give_negative_elapsed_time() -> None:
    """A transition, observation or first successful use can never predate the last segment."""
    day3 = NOW + timedelta(days=3)
    base = RetentionState.from_entry(entry("a"), _EPHEMERAL, NOW)
    state = base.transition(_STANDARD, day3)
    assert state.strength_at(NOW) == state.strength
    changed = state.transition(_DURABLE, NOW)
    assert changed.anchored_at == day3
    assert changed.strength == state.strength
    advanced = changed.advance(NOW)
    assert advanced.anchored_at == day3
    used = changed.record_use(_question(1), NOW, succeeded=True)
    assert used.anchored_at == day3
    assert used.strength > changed.strength


def test_only_distinct_successful_question_uses_reinforce_with_diminishing_returns() -> None:
    """Failed attempts leave the entitlement for the fallback, and replays stay idempotent."""
    state = RetentionState.from_entry(entry("a"), _EPHEMERAL, NOW)
    for number in (1, 1, 2):
        assert state.record_use(_question(number), NOW, succeeded=False) == state
    first = state.record_use(_question(1), NOW, succeeded=True)
    assert first.level == _EPHEMERAL
    restored = RetentionState.model_validate_json(first.model_dump_json())
    later = NOW + timedelta(days=1)
    assert restored.record_use(_question(1), later, succeeded=True) == first
    assert restored.record_use(_question(2), later, succeeded=False) == first
    second = restored.record_use(_question(1, "other-root"), NOW, succeeded=True)
    assert second.level == _STANDARD
    assert 0 < second.strength - first.strength < first.strength - state.strength
    assert len(second.question_uses) == 2


def test_hysteresis_keeps_class_between_thresholds_and_demotes_at_lower_threshold() -> None:
    """A promoted memory remains durable through ordinary decay and steps down when weak."""
    state = RetentionState.from_entry(entry("a"), _EPHEMERAL, NOW)
    for number in range(1, 6):
        state = state.record_use(_question(number), NOW, succeeded=True)
    assert state.level == _DURABLE
    observed = state.advance(NOW + timedelta(days=60))
    assert 0.75 < observed.strength < 2
    assert observed.level == _DURABLE
    weak = observed.advance(NOW + timedelta(days=120))
    assert weak.strength == pytest.approx(state.strength / 4)
    assert weak.level == _STANDARD
    expired = weak.advance(NOW + timedelta(days=360))
    assert expired.level == _EPHEMERAL
    assert expired.strength == pytest.approx(0.05)
    assert expired.memory_id == state.memory_id


def test_legacy_retrieval_keeps_decay_floor_and_fixed_reinforcement() -> None:
    """The existing entry-only API retains its default half-life, gain and cap."""
    legacy = entry("legacy")
    day14 = NOW + timedelta(days=14)
    policy = MemoryPolicy()
    assert refreshed(legacy, day14, policy).current_strength == 0.5
    assert current_strength(legacy, NOW + timedelta(days=700), policy) == 0.05
    first = reinforced(legacy, NOW, policy)
    second = reinforced(first, NOW, policy)
    assert first.strength == 1.5
    assert second.strength == 2
    assert reinforced(legacy.model_copy(update={"strength": 2.9}), NOW, policy).strength == 3


def test_store_reads_use_declared_retention_before_bilingual_ranking_and_top_k(
    db: Database,
) -> None:
    """A durable fourth-place memory enters the prompt, while omitted classes use legacy decay."""
    items = sorted(
        [create_memory(db, MemoryCreate(content="指标口径"), clock=lambda: NOW) for _ in range(4)],
        key=lambda item: item.id,
    )
    later = NOW + timedelta(days=14)
    query = "metric definition"
    default = select_memories(db, query, clock=lambda: later)
    assert [item.id for item in default.entries] == [item.id for item in items[:3]]
    states = (
        RetentionState.from_entry(items[0], _EPHEMERAL, NOW),
        RetentionState.from_entry(items[3], _DURABLE, NOW),
    )
    selected = select_memories(db, query, clock=lambda: later, retention=states)
    ranked = list_memories(db, query=query, clock=lambda: later, retention=states)
    expected = [items[3].id, items[1].id, items[2].id, items[0].id]
    assert [item.id for item in selected.entries] == expected[:3]
    assert [item.id for item in ranked] == expected
    assert [item.current_strength for item in ranked] == pytest.approx(
        [2 ** (-14 / 60), 0.5, 0.5, 0.05]
    )
    assert select_memories(db, query, clock=lambda: later) == default


def test_strength_projection_requires_an_unambiguous_matching_memory_identity(db: Database) -> None:
    """Two snapshots for a memory or a snapshot for another entry cannot affect its score."""
    first, second = entry("a"), entry("b")
    state = RetentionState.from_entry(first, _DURABLE, NOW)
    day60 = NOW + timedelta(days=60)
    assert current_strength(first, day60, MemoryPolicy(), retention=state) == 0.5
    assert refreshed(first, day60, MemoryPolicy(), retention=state).current_strength == 0.5
    with pytest.raises(ValueError, match="memory"):
        current_strength(second, NOW, MemoryPolicy(), retention=state)
    with pytest.raises(ValueError, match="memory"):
        select_memories(db, "billing report", retention=(state, state))


def test_failed_attempts_at_service_boundary_leave_durable_question_key_unused(
    db: Database,
) -> None:
    """Only the first success commits a use for the root question, even after multiple failures."""
    memory = create_memory(db, MemoryCreate(content="指标口径"), clock=lambda: NOW)
    scope = _question(1, create(db, ConversationCreate()).id)
    for _ in range(3):
        reinforce_memories(db, [memory.id], scope=scope, succeeded=False, clock=lambda: NOW)
    assert get_memory(db, memory.id, clock=lambda: NOW) == memory
    for _ in range(2):
        reinforce_memories(db, [memory.id], scope=scope, succeeded=True, clock=lambda: NOW)
    used = get_memory(db, memory.id, clock=lambda: NOW)
    assert used.strength == used.current_strength == 1.5


@pytest.mark.parametrize("version", [True, 1.0, 2])
def test_snapshot_rejects_unknown_or_coerced_version(version: object) -> None:
    """Replay selects the named integer policy version unambiguously."""
    state = RetentionState.from_entry(entry("a"), _STANDARD, NOW)
    with pytest.raises(ValidationError, match="version"):
        RetentionState.model_validate({**state.model_dump(), "version": version})


def test_snapshot_rejects_duplicate_question_scopes() -> None:
    """An imported snapshot cannot inflate the successful-question count by repetition."""
    state = RetentionState.from_entry(entry("a"), _STANDARD, NOW)
    scope = _question(1)
    with pytest.raises(ValidationError, match="question"):
        RetentionState.model_validate({**state.model_dump(), "question_uses": [scope, scope]})


def test_reinforcement_saturates_without_changing_fact_or_creating_confirmation() -> None:
    """Repeated use of a known false statement changes only its ranking weight."""
    fact = entry("incorrect", "The square of two is five")
    state = RetentionState.from_entry(fact, _STANDARD, NOW)
    for number in range(1, 101):
        state = state.record_use(_question(number), NOW, succeeded=True)
    assert 2.9 < state.strength <= 3
    assert state.level == _DURABLE
    assert refreshed(fact, NOW, MemoryPolicy(), retention=state) == fact.model_copy(
        update={"current_strength": state.strength}
    )


def test_missing_numeric_threshold_cannot_bridge_two_conflicting_sources() -> None:
    """A less specific neighbor cannot indirectly absorb two incompatible threshold values."""
    items = [
        entry("a", _POLICY_EN.format("keep")),
        entry("b", _POLICY_EN.format("keep 30")),
        entry("c", _POLICY_EN.format("keep 90")),
    ]
    assert all(_jaccard(items[0].content, item.content) >= 0.8 for item in items[1:])
    result = consolidate(items, NOW, MemoryPolicy(max_entries=2))
    assert all(not item.source_memory_ids for item in result)


def test_repeated_local_clock_hour_counts_actual_elapsed_time() -> None:
    """Two equal wall-clock readings separated by a timezone fold are one hour apart."""
    first = datetime(2026, 11, 1, 1, tzinfo=ZoneInfo("America/New_York"))
    second = first.replace(fold=1)
    fact = entry("a").model_copy(update={"reinforced_at": first})
    state = RetentionState.from_entry(fact, _EPHEMERAL, first)
    after = state.transition(_STANDARD, second)
    assert after.strength == pytest.approx(2 ** (-1 / 72))
    assert after.strength_at(first) == after.strength


def test_unknown_fact_shape_cannot_be_fused_with_a_declared_fact() -> None:
    """An unrecognized slot cannot be silently dropped from a potential duplicate."""
    fact = FactSlots(subject="regional finance dataset", predicate="weekly export", value="CSV")
    declared = entry("a", fact.model_dump_json())
    extended = entry("b", declared.content[:-1] + ',"extra":1}')
    assert _jaccard(declared.content, extended.content) >= 0.8
    result = consolidate_with_report([declared, extended], NOW, MemoryPolicy(max_entries=1))
    assert [veto.reason for veto in result.conflicts] == ["fact_format"]
    assert all(not item.source_memory_ids for item in result.entries)


@pytest.mark.parametrize(
    ("value_fields", "reason"),
    [
        ('"value":0.100000000000000001', "slot:value"),
        ('"value":0.9,"value":0.1', "fact_format"),
    ],
)
def test_fact_values_survive_rounding_and_ambiguous_fields(value_fields: str, reason: str) -> None:
    """Neither float rounding nor a repeated JSON key can conceal a changed threshold."""
    prefix = '{"subject":"monthly revenue quality check","predicate":"minimum threshold",'
    first = entry("a", prefix + '"value":0.1}')
    second = entry("b", prefix + value_fields + "}")
    assert _jaccard(first.content, second.content) >= 0.8
    report = consolidate_with_report([first, second], NOW, MemoryPolicy(max_entries=1))
    assert [conflict.reason for conflict in report.conflicts] == [reason]
    assert all(not item.source_memory_ids for item in report.entries)


def test_retention_snapshots_cannot_restore_deleted_archived_or_out_of_scope_entries(
    db: Database,
) -> None:
    """Caller-owned weights only apply to facts currently visible to the selected dataset."""
    subject = create_dataset(db, DatasetInput(name="Current dataset"))
    other = create_dataset(db, DatasetInput(name="Other dataset"))
    old = create_memory(db, MemoryCreate(content="指标口径的历史审核"), clock=lambda: NOW)
    later = NOW + timedelta(days=14)
    active = create_memory(
        db,
        MemoryCreate(content="指标口径的本期定义", dataset_id=subject.id),
        clock=lambda: later,
        policy=MemoryPolicy(max_entries=1),
    )
    assert get_memory(db, old.id, clock=lambda: later).archived
    outside = create_memory(
        db, MemoryCreate(content="指标口径的其他定义", dataset_id=other.id), clock=lambda: later
    )
    removed = create_memory(db, MemoryCreate(content="指标口径的过期定义"), clock=lambda: later)
    states = tuple(
        RetentionState.from_entry(item, _DURABLE, later) for item in (old, outside, removed)
    )
    delete_memory(db, removed.id, clock=lambda: later)
    selected = select_memories(
        db, "metric definition", subject.id, retention=states, clock=lambda: later
    )
    assert selected.entries == [active]
    assert all(item.content not in selected.text for item in (old, outside, removed))
