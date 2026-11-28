# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Bilingual recall, safe portable archives and the native CLI use only local fixtures."""

from __future__ import annotations

import json
import shutil
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import func, select

from datakeel import cli
from datakeel.actions.models import ExecuteRequest
from datakeel.actions.service import execute_plan, prepare_action
from datakeel.cli import memory
from datakeel.core.context_tokens import estimate_tokens
from datakeel.core.errors import AuthorizationError, ConflictError, NotFoundError, ValidationError
from datakeel.core.memory_models import MemoryCreate
from datakeel.core.models import JsonDocument, new_id
from datakeel.dataset_store.dataset_service import DatasetInput, create_dataset
from datakeel.memory import vocabulary
from datakeel.memory.portability import (
    MemoryArchive,
    PortableMemory,
    export_archive,
    plan_import,
    read_archive,
    write_archive,
)
from datakeel.memory.retrieval import search_entries, select_entries
from datakeel.memory.service import create_memory, delete_memory, list_memories, select_memories
from datakeel.memory.synonyms import expanded_tokens
from datakeel.storage.memory_rows import MemoryWriteRow
from tests.core.pii_samples import card, identity
from tests.memory.helpers import NOW, entry

if TYPE_CHECKING:
    from pathlib import Path

    from datakeel.storage.database import Database

pytestmark = pytest.mark.usefixtures("offline_network")

PAIRS = (
    ("指标口径", "metric definition"),
    ("华东区零售额", "East China retail revenue"),
    ("跨划分泄漏", "cross-split leakage"),
    ("质量阈值", "quality threshold"),
    ("发票 质量阈值", "billing quality thresholds"),
    ("华南发货金额", "Southern China shipped value"),
    ("终端实付金额 定义", "paid amount definition"),
    ("华东零售渠道", "Eastern China retail channel"),
    ("血缘审计", "data lineage audit"),
    ("隐私脱敏", "privacy redaction"),
    ("审批审计", "approval audit"),
)


@pytest.mark.parametrize(("chinese", "english"), PAIRS)
@pytest.mark.parametrize("reverse", [False, True])
def test_crosslingual_recall_uses_bundled_contracts_in_both_directions(
    chinese: str, english: str, *, reverse: bool
) -> None:
    """Chinese/English governance, metric names, glossary terms and dimension values align."""
    content, query = (english, chinese) if reverse else (chinese, english)
    matching = entry("matching", content)
    assert select_entries([entry("unrelated", "purple butterflies"), matching], query).entries == [
        matching
    ]
    assert search_entries([matching], query) == [matching]


@pytest.mark.parametrize("query", ["turnover turnover", "billing billing", "invoice", "发票"])
def test_synonyms_do_not_inflate_one_word_into_two_distinct_tokens(query: str) -> None:
    """Appending every synonym would incorrectly admit these single-concept questions."""
    assert select_entries([entry("one", "revenue invoice")], query).entries == []


@pytest.mark.parametrize(
    "query", ["East East", "Eastern", "collections collections", "billings billings"]
)
def test_multiword_canonical_alias_keeps_the_literal_query_evidence_minimum(query: str) -> None:
    """A one-word alias for a multiword phrase cannot bypass the original retrieval minimum."""
    assert (
        select_entries([entry("one", "East China payment amount sales amount")], query).text == ""
    )


def test_normalization_preserves_literal_unknowns_and_matches_full_english_words() -> None:
    """Width, underscores and hyphens normalize without matching inside unrelated words."""
    wide = "".join(chr(ord(character) + 0xFEE0) for character in "METRIC")
    assert expanded_tokens(wide + "_definition") == expanded_tokens("指标口径")
    assert expanded_tokens("billingual") == ["billingual"]
    assert expanded_tokens("𠀀𠀁 xyz_001") == ["𠀀𠀁", "xyz", "001"]


def test_ambiguous_aliases_do_not_merge_incompatible_metric_definitions() -> None:
    """Sales and retail revenue stay distinct even though both declare 营业额 as an alias."""
    sales = entry("sales", "Sales amount")
    retail = entry("retail", "Retail revenue")
    assert select_entries([sales, retail], "零售额").entries == [retail]
    assert select_entries([sales, retail], "销售额").entries == [sales]
    assert select_entries([sales, retail], "营业额").entries == []


def test_crosslingual_selection_keeps_top_three_ties_archives_and_utf8_budget() -> None:
    """Canonical tokens do not change deterministic ordering or serialized context bounds."""
    entries = [entry(identifier, "质量阈值") for identifier in ("d", "c", "b", "a")]
    archived = entry("archived", "quality threshold").model_copy(update={"archived": True})
    assert [
        item.id for item in select_entries([archived, *entries], "quality threshold").entries
    ] == ["a", "b", "c"]
    assert select_entries(entries, "quality threshold") == select_entries(
        list(reversed(entries)), "quality threshold"
    )
    long = [entry(identifier, "质量阈值 " + "中" * 140) for identifier in ("a", "b", "c")]
    selected = select_entries(long, "quality threshold")
    assert len(selected.entries) == 2
    assert estimate_tokens(selected.text) + 16 <= 1200
    assert json.loads(selected.text)[2] == [[item.id, item.content] for item in selected.entries]


def test_crosslingual_recall_keeps_dataset_and_deletion_boundaries(db: Database) -> None:
    """Only global and current dataset entries survive a fresh bilingual retrieval."""
    dataset = create_dataset(db, DatasetInput(name="Generated dataset"))
    global_entry = create_memory(db, MemoryCreate(content="指标口径"), clock=lambda: NOW)
    scoped = create_memory(
        db, MemoryCreate(content="指标口径", dataset_id=dataset.id), clock=lambda: NOW
    )
    assert [item.id for item in select_memories(db, "metric definition").entries] == [
        global_entry.id
    ]
    assert {item.id for item in select_memories(db, "metric definition", dataset.id).entries} == {
        global_entry.id,
        scoped.id,
    }
    delete_memory(db, global_entry.id)
    assert select_memories(db, "metric definition").text == ""
    assert [item.id for item in select_memories(db, "metric definition", dataset.id).entries] == [
        scoped.id
    ]


def test_packaged_contracts_match_checkout_vocabulary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Installed wheels reuse bundled files without relying on the current working directory."""
    expected = vocabulary.load_concepts()
    root = vocabulary.contracts_root()
    package = tmp_path / "datakeel"
    bundled = package / "_contracts"
    for directory in ("standards", "semantic-layer"):
        shutil.copytree(root / directory, bundled / directory)
    monkeypatch.setattr(vocabulary, "__file__", str(package / "memory" / "vocabulary.py"))
    assert vocabulary.contracts_root() == bundled
    assert vocabulary.load_concepts() == expected


def test_invalid_vocabulary_fails_explicitly(tmp_path: Path) -> None:
    """Missing contracts never silently downgrade bilingual recall."""
    with pytest.raises(ValidationError, match="bundled memory vocabulary"):
        vocabulary.load_concepts(tmp_path)


def _archive_file(path: Path, *memories: PortableMemory) -> Path:
    write_archive(path, MemoryArchive(version=1, memories=tuple(memories)))
    return path


def _dispatch(db: Database, *arguments: str) -> None:
    memory.dispatch(db, cli.parser().parse_args(["memory", *arguments]))


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ([], {"global", "first", "second"}),
        (["--scope", "global"], {"global"}),
        (["--scope", "dataset"], {"first", "second"}),
        (["--dataset-id", "first"], {"first"}),
        (["--scope", "dataset", "--dataset-id", "first"], {"first"}),
    ],
)
def test_export_filters_exact_scope_and_excludes_archives(
    flags: list[str], expected: set[str]
) -> None:
    """A dataset export must not accidentally include global or other dataset memories."""
    entries = [
        entry("global", "global"),
        entry("first", "first").model_copy(update={"dataset_id": "first"}),
        entry("second", "second").model_copy(update={"dataset_id": "second"}),
        entry("old", "old").model_copy(update={"archived": True}),
    ]
    args = cli.parser().parse_args(["memory", "export", "--output", "unused.json", *flags])
    archive = export_archive(entries, scope=args.scope, dataset_id=args.dataset_id)
    assert {item.content for item in archive.memories} == expected


def test_export_redacts_legacy_values_and_omits_private_provenance(tmp_path: Path) -> None:
    """Raw synthetic privacy fixtures are scrubbed again even for older stored content."""
    secret = "sk-" + "a1B2c3D4" * 4
    content = (
        f"user@example.org; phone=+1 (415) 555-0123; "
        f"id={identity()}; card={card()}; secret={secret}"
    )
    archive = export_archive([entry("private-memory-id", content)])
    output = tmp_path / "memory.json"
    write_archive(output, archive)
    assert read_archive(output) == archive
    assert archive.memories[0].content.count("[REDACTED]") == 5
    assert set(json.loads(output.read_text())) == {"version", "memories"}
    assert set(json.loads(output.read_text())["memories"][0]) == {"content", "dataset_id"}
    assert "private-memory-id" not in output.read_text()
    assert output.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(
    "document",
    [
        "{",
        "[]",
        '{"memories": []}',
        '{"version": 2, "memories": []}',
        '{"version": true, "memories": []}',
        '{"version": 1.0, "memories": []}',
        '{"version": 1, "memories": [], "unknown": true}',
        '{"version": 1, "memories": [{"content": "   "}]}',
        '{"version": 1, "memories": [{"content": 12}]}',
        '{"version": 1, "memories": [{"content": "value", "dataset_id": 12}]}',
        '{"version": 1, "memories": [{"content": "value", "source_conversation_id": "private"}]}',
        json.dumps({"version": 1, "memories": [{"content": "a" * 6001}]}),
        json.dumps(
            {"version": 1, "memories": [{"content": "value", "dataset_id": "user@example.org"}]}
        ),
    ],
)
def test_invalid_import_is_rejected_before_any_writes(
    db: Database, tmp_path: Path, document: str
) -> None:
    """Schema errors are content-free and cannot leave a partially imported archive."""
    path = tmp_path / "invalid.json"
    path.write_text(document)
    with pytest.raises(ValidationError, match="Invalid memory archive") as failure:
        _dispatch(db, "import", str(path))
    assert "user@example.org" not in str(failure.value)
    assert list_memories(db) == []


def test_import_deduplicates_after_redaction_and_preserves_scope(
    db: Database, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Repeated files, duplicate rows and equivalent sanitized content create one row per scope."""
    dataset = create_dataset(db, DatasetInput(name="Generated dataset"))
    create_memory(db, MemoryCreate(content="Review metric definition"))
    path = _archive_file(
        tmp_path / "in.json",
        PortableMemory(content=" REVIEW   metric definition "),
        PortableMemory(content="Review metric definition", dataset_id=dataset.id),
        PortableMemory(content="Contact user@example.org"),
        PortableMemory(content="Contact other@example.org"),
    )
    _dispatch(db, "import", str(path), "--json")
    assert json.loads(capsys.readouterr().out) == {"imported": 2, "skipped": 2, "dry_run": False}
    entries = list_memories(db)
    assert len(entries) == 3
    assert any(item.dataset_id == dataset.id for item in entries)
    assert any(item.content == "Contact [REDACTED]" for item in entries)
    _dispatch(db, "import", str(path), "--json")
    assert json.loads(capsys.readouterr().out) == {"imported": 0, "skipped": 4, "dry_run": False}
    with db.session() as session:
        assert session.scalar(select(func.count()).select_from(MemoryWriteRow)) == 3


def test_import_dry_run_writes_neither_memories_nor_replay_records(
    db: Database, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A preview is side-effect-free and uses the same deduplication plan as actual import."""
    path = _archive_file(tmp_path / "in.json", PortableMemory(content="指标口径"))
    _dispatch(db, "import", str(path), "--dry-run", "--json")
    assert json.loads(capsys.readouterr().out) == {"imported": 1, "skipped": 0, "dry_run": True}
    assert list_memories(db) == []
    with db.session() as session:
        assert session.scalar(select(func.count()).select_from(MemoryWriteRow)) == 0
    _dispatch(db, "import", str(path))
    assert "Imported 1 memories" in capsys.readouterr().out


def test_import_preflights_all_destination_datasets(db: Database, tmp_path: Path) -> None:
    """A missing later dataset cannot leave earlier valid entries committed."""
    path = _archive_file(
        tmp_path / "in.json",
        PortableMemory(content="valid global"),
        PortableMemory(content="missing dataset", dataset_id="missing"),
    )
    with pytest.raises(NotFoundError):
        _dispatch(db, "import", str(path))
    assert list_memories(db) == []


def test_import_reuses_durable_service_keys_and_respects_explicit_deletion(
    db: Database, tmp_path: Path
) -> None:
    """A repeated imported write cannot resurrect an explicitly deleted memory."""
    path = _archive_file(tmp_path / "in.json", PortableMemory(content="Quality threshold"))
    archive = read_archive(path)
    first = plan_import(archive, [])
    assert first == plan_import(archive, [])
    _dispatch(db, "import", str(path))
    delete_memory(db, list_memories(db)[0].id)
    with pytest.raises(ConflictError, match="was deleted"):
        _dispatch(db, "import", str(path))
    assert list_memories(db) == []


def test_import_propagates_actor_to_the_existing_write_guard(db: Database, tmp_path: Path) -> None:
    """A CLI import cannot bypass the memory service's server-authorized write scope."""
    for user, roles in (("local", []), ("observer", ["acceptance"])):
        plan = prepare_action(
            db,
            "manage_users",
            JsonDocument(
                {"request_id": new_id(), "operation": "create", "user_id": user, "role_ids": roles}
            ),
        )
        execute_plan(db, plan.id, ExecuteRequest(plan_digest=plan.plan_digest))
    path = _archive_file(tmp_path / "in.json", PortableMemory(content="Explicit memory"))
    with pytest.raises(AuthorizationError):
        _dispatch(db, "import", str(path), "--actor", "observer")
    assert list_memories(db) == []


def test_cli_export_round_trip_and_invalid_global_filter(
    db: Database, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The real command registers required paths and emits an importable redacted archive."""
    create_memory(db, MemoryCreate(content="指标口径 user@example.org"))
    output = tmp_path / "out.json"
    _dispatch(db, "export", "--output", str(output), "--scope", "global")
    assert "Exported 1 memories" in capsys.readouterr().out
    assert read_archive(output).memories[0].content == "指标口径 [REDACTED]"
    _dispatch(db, "import", str(output), "--dry-run")
    assert "Would import 0 memories; skipped 1" in capsys.readouterr().out
    with pytest.raises(ValidationError, match="Global scope"):
        _dispatch(
            db, "export", "--output", str(output), "--scope", "global", "--dataset-id", "anything"
        )
    _dispatch(db, "export", "--output", str(output), "--json")
    assert json.loads(capsys.readouterr().out) == json.loads(output.read_text())


def test_export_rejects_sensitive_scope_without_echoing_it() -> None:
    """Redacting an identity would silently change scope, so reject it with a clean error."""
    sensitive = entry("sensitive").model_copy(update={"dataset_id": "user@example.org"})
    with pytest.raises(ValidationError, match="sensitive dataset ID") as failure:
        export_archive([sensitive])
    assert "user@example.org" not in str(failure.value)


def test_failed_export_preserves_previous_file_and_removes_temporary_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed atomic replacement cannot truncate the last successful export."""
    output = tmp_path / "out.json"
    output.write_text("original")

    def fail(_source: Path, _target: Path) -> Path:
        msg = "Generated replacement failure"
        raise OSError(msg)

    monkeypatch.setattr("datakeel.memory.portability.Path.replace", fail)
    with pytest.raises(OSError, match="replacement failure"):
        write_archive(output, MemoryArchive(version=1, memories=()))
    assert output.read_text() == "original"
    assert list(tmp_path.iterdir()) == [output]


def test_import_skips_archived_duplicates_and_reports_missing_files(tmp_path: Path) -> None:
    """Existing archived content stays archived, and missing input has a clean validation error."""
    archive = MemoryArchive(version=1, memories=(PortableMemory(content="指标口径"),))
    archived = entry("old", "指标口径").model_copy(update={"archived": True})
    plan = plan_import(archive, [archived])
    assert plan.requests == ()
    assert plan.skipped == 1
    with pytest.raises(ValidationError, match="Invalid memory archive"):
        read_archive(tmp_path / "missing.json")
