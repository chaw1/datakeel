# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise both precedent readers through the real command grammar and grant boundary."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from datakeel import cli
from datakeel.cli import precedents
from datakeel.core.annotation_precedents import AnnotationPrecedents
from datakeel.core.data_asset_models import AccessContext, AssetUsageQuery
from datakeel.core.errors import ValidationError
from datakeel.core.models import AssetRef, JsonDocument
from datakeel.core.production_precedents import ProductionPrecedents
from datakeel.harness.annotation_cases import seed_annotation_qa_demo
from datakeel.ontology.functions import invoke_function
from datakeel.storage.data_asset_access import list_usage
from datakeel.storage.database import Database
from datakeel.storage.tool_invocations import list_invocations
from tests.assets.entry_helpers import grant, publish, revoke
from tests.db_templates import restart_database
from tests.production_helpers import production_fixture
from tests.storage.datasheet_helpers import dataset_versions
from tests.storage.test_production_precedents import (
    box_record,
    save_model_draft,
    submit_human_revision,
)

if TYPE_CHECKING:
    from pathlib import Path

    from tests.cli.conftest import Invoke

_PROTECTED = "DATAKEEL_MCP_PROTECTED_CONFIG"
_ACCESS = AccessContext(actor="local", entry="mcp", scope="query")
_SOURCES = [("annotation", "dataset"), ("production", "project", "task")]


@pytest.fixture
def reader(invoke: Invoke, db: Database, monkeypatch: pytest.MonkeyPatch) -> Invoke:
    """Give each CLI read a disposable engine with the test's private database and schema."""

    def unexpected(*args: object, **kwargs: object) -> None:
        pytest.fail("Unexpected routing startup, gateway or migration")

    monkeypatch.delenv(_PROTECTED, raising=False)
    monkeypatch.setattr(precedents, "Database", lambda: restart_database(db))
    monkeypatch.setattr(cli, "load_config", unexpected)
    monkeypatch.setattr(cli, "serve", unexpected)
    monkeypatch.setattr(Database, "migrate", unexpected)
    return invoke


def test_annotation_cli_matches_pinned_evidence_and_labels_the_previous_sample(
    db: Database, reader: Invoke, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The harbor span example identifies an earlier inspected sample and a new suspicion."""
    demo = seed_annotation_qa_demo(db, tmp_path)
    command = ("precedents", "annotation", demo.dataset_id)
    params = JsonDocument(
        {
            "dataset_id": demo.dataset_id,
            "version_id": demo.version_id,
            "code": "invalid_span",
            "limit": 5,
        }
    )
    expected = invoke_function(db, "annotation_precedents", params, access=_ACCESS)
    report = AnnotationPrecedents.model_validate(expected.data)
    reader(
        *command,
        "--version-id",
        demo.version_id,
        "--code",
        "invalid_span",
        "--limit",
        "5",
        "--json",
        "--lang",
        "zh",
    )
    captured = capsys.readouterr()
    assert captured.out == report.model_dump_json() + "\n"
    assert captured.err == ""
    assert "reviewer confirmed" not in captured.out
    (match,) = report.matches
    assert match.previous_sample_id != match.sample_id
    assert match.inspection_status == "defective"
    assert not report.automatic_application

    reader(*command)
    english = capsys.readouterr().out
    assert f"Current batch {demo.reworked_batch_id}" in english
    assert f"Current sample {match.sample_id}" in english
    assert f"Previous sample {match.previous_sample_id}" in english
    assert "Inspection applies to the old sample only" in english
    reader(*command, "--lang", "zh")
    chinese = capsys.readouterr().out
    assert f"版本 {demo.version_id}" in chinese
    assert f"{demo.initial_batch_id} → {demo.reworked_batch_id}" in chinese
    assert "旧样本抽检不合格" in chinese
    assert "独立复核当前疑点" in chinese
    reader(*command, "--code", "bbox_missing", "--json")
    filtered = AnnotationPrecedents.model_validate_json(capsys.readouterr().out)
    assert filtered.status == "no_findings"
    assert filtered.matches == ()


def test_annotation_cli_pins_old_versions_and_rejects_an_unknown_pin(
    db: Database, reader: Invoke, capsys: pytest.CaptureFixture[str]
) -> None:
    """Explicit version selection must neither follow the head nor fall back when missing."""
    dataset, previous, current = dataset_versions(db)
    command = ("precedents", "annotation", dataset, "--json")
    reader(*command)
    latest = AnnotationPrecedents.model_validate_json(capsys.readouterr().out)
    assert latest.version_id == current
    reader(*command, "--version-id", previous)
    historical = AnnotationPrecedents.model_validate_json(capsys.readouterr().out)
    assert historical.version_id == previous
    with pytest.raises(ValidationError, match="Version not found"):
        reader(*command, "--version-id", "absent")
    assert capsys.readouterr().out == ""


def test_production_cli_keeps_contrary_edits_when_limiting_examples(
    db: Database, reader: Invoke, capsys: pytest.CaptureFixture[str]
) -> None:
    """Use independently approved increases, decreases and unchanged counts in one project."""
    project, tasks = production_fixture(db, "group", count=4)
    for task, count in zip(tasks[:-1], (2, 0, 1), strict=True):
        save_model_draft(db, task)
        submit_human_revision(db, task, box_record(task, count))
    target = tasks[-1]
    revision = save_model_draft(db, target)
    command = ("precedents", "production", project.id, target.id)
    params = JsonDocument({"project_id": project.id, "task_id": target.id, "limit": 1})
    expected = invoke_function(db, "production_precedents", params, access=_ACCESS)
    report = ProductionPrecedents.model_validate(expected.data)
    reader(*command, "--limit", "1", "--json")
    captured = capsys.readouterr()
    assert captured.out == report.model_dump_json() + "\n"
    assert captured.err == ""
    assert "private reviewer text" not in captured.out
    assert report.conflicting
    assert len(report.examples) == 1
    assert (report.changed_tasks, report.unchanged_tasks) == (2, 1)

    reader(*command, "--lang", "en")
    english = capsys.readouterr().out
    assert f"Current draft {revision}" in english
    assert "Counts changed in both directions" in english
    assert "decreased 1 → 0" in english
    assert "increased 1 → 2" in english
    assert "unchanged 1 → 1" in english
    assert "Do not copy an earlier edit" in english
    reader(*command, "--limit", "1", "--lang", "zh")
    chinese = capsys.readouterr().out
    assert f"任务 {target.id}" in chinese
    assert "同类数量既有增加也有减少" in chinese
    assert "人工改动 2 项  未改动 1 项" in chinese
    assert f"审核记录 {report.examples[0].review_id}" in chinese
    assert chinese.count("审核记录") == 1
    assert "勿直接套用旧修改" in chinese


def test_cli_rechecks_the_version_grant_before_printing_any_output(
    db: Database, reader: Invoke, capsys: pytest.CaptureFixture[str]
) -> None:
    """Revoking one version grant blocks both routes without returning partial evidence."""
    project, (target, source, _) = production_fixture(db, "group")
    save_model_draft(db, source)
    submit_human_revision(db, source, box_record(source, 2))
    save_model_draft(db, target)
    asset = publish(db, AssetRef(asset_id=project.dataset_id, version=project.version_id))
    grant_id = grant(db, asset, "valid", "query")
    assert grant_id is not None
    reader("precedents", "production", project.id, target.id, "--json")
    output = ProductionPrecedents.model_validate_json(capsys.readouterr().out)
    assert output.status == "matched"
    revoke(db, grant_id)
    for command in (
        ("annotation", project.dataset_id, "--json"),
        ("production", project.id, target.id, "--lang", "zh"),
    ):
        with pytest.raises(ValidationError, match="query grant") as error:
            reader("precedents", *command)
        assert target.id not in str(error.value)
        assert source.id not in str(error.value)
        assert "private reviewer text" not in str(error.value)
        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""
    (usage,) = list_usage(db, AssetUsageQuery(asset_id=asset.id))
    assert (usage.actor, usage.entry, usage.scope) == ("local", "mcp", "query")
    assert [row.status for row in list_invocations(db)].count("FAILED") == 2


@pytest.mark.parametrize("source", _SOURCES)
@pytest.mark.parametrize("setting", ["", "protected.json"])
def test_cli_never_downgrades_a_protected_configuration(
    invoke: Invoke, monkeypatch: pytest.MonkeyPatch, source: tuple[str, ...], setting: str
) -> None:
    """Refuse protected mode before opening even a local store."""
    monkeypatch.setenv(_PROTECTED, setting)
    monkeypatch.setattr(precedents, "Database", lambda: pytest.fail("unexpected database access"))
    with pytest.raises(ValueError, match=_PROTECTED):
        invoke("precedents", *source, "--json")


def test_cli_does_not_create_a_missing_sqlite_database(
    invoke: Invoke,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An absent database yields no fabricated examples and no schema initialization."""
    path = tmp_path / "missing.db"
    monkeypatch.delenv(_PROTECTED, raising=False)
    monkeypatch.setenv("DATAKEEL_DATABASE_URL", f"sqlite:///{path}")
    with pytest.raises(ValidationError, match="Database missing"):
        invoke("precedents", "annotation", "dataset", "--json")
    assert not path.exists()
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("source", _SOURCES)
@pytest.mark.parametrize("limit", ["0", "6", "1.5"])
def test_cli_rejects_limits_outside_the_bounded_integer_range(
    invoke: Invoke, monkeypatch: pytest.MonkeyPatch, source: tuple[str, ...], limit: str
) -> None:
    """Parser errors must never reach a domain read."""
    monkeypatch.setattr(precedents, "Database", lambda: pytest.fail("unexpected database access"))
    with pytest.raises(SystemExit, match="2"):
        invoke("precedents", *source, "--limit", limit)
