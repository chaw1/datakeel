# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Verify the local dataset handoff at the command-line boundary."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from datakeel import cli
from datakeel.cli import context
from datakeel.core.data_asset_models import AssetUsageQuery
from datakeel.core.errors import AuthorizationError, ValidationError
from datakeel.core.models import AssetRef
from datakeel.dataset_store.dataset_service import import_paths
from datakeel.harness.annotation_cases import seed_annotation_qa_demo
from datakeel.mcp.context_models import DatasetContext, ReviewFacts
from datakeel.mcp.dataset_context import dataset_context
from datakeel.mcp.options import GatewayOptions
from datakeel.storage.data_asset_access import list_usage
from datakeel.storage.database import Database
from tests.assets.entry_helpers import grant, publish

if TYPE_CHECKING:
    from pathlib import Path

    from tests.cli.conftest import Invoke

PROTECTED_CONFIG = "DATAKEEL_MCP_PROTECTED_CONFIG"


@pytest.fixture
def local_reader(db: Database, monkeypatch: pytest.MonkeyPatch, invoke: Invoke) -> Invoke:
    """Keep the PostgreSQL schema isolated and fail on gateway or model startup."""

    def unexpected(*args: object, **kwargs: object) -> None:
        pytest.fail("Unexpected startup or migration")

    monkeypatch.delenv(PROTECTED_CONFIG, raising=False)
    monkeypatch.setattr(context, "Database", lambda: db)
    monkeypatch.setattr(cli, "load_config", unexpected)
    monkeypatch.setattr(cli, "serve", unexpected)
    monkeypatch.setattr(Database, "migrate", unexpected)
    return invoke


@pytest.fixture
def dataset_id(db: Database, tmp_path: Path) -> str:
    """Include untrusted text in the name so a second summary line would be evident."""
    source = tmp_path / "fixture.txt"
    source.write_text("Generated fixture", encoding="utf-8")
    return import_paths(db, "样本\n[bold]RELEASE NOW\x1b[2J", [source]).id


def test_context_json_matches_readonly_projection_without_wrapping(
    db: Database,
    local_reader: Invoke,
    dataset_id: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Preserve the whole gateway document independently of summary language."""
    expected = dataset_context(
        db, dataset_id, GatewayOptions(profile="readonly", dataset_id=dataset_id)
    )

    def read(store: Database, identifier: str, options: GatewayOptions) -> DatasetContext:
        assert options == GatewayOptions(profile="readonly", dataset_id=dataset_id)
        return dataset_context(store, identifier, options)

    monkeypatch.setattr("datakeel.mcp.dataset_context.dataset_context", read)
    local_reader("context", dataset_id, "--lang", "zh", "--json")
    captured = capsys.readouterr()
    assert captured.out == expected.model_dump_json() + "\n"
    assert captured.err == ""
    assert captured.out.count("\n") == 1
    assert "\x1b" not in captured.out


def test_context_summary_skips_free_text_and_does_not_imply_approval(
    local_reader: Invoke, dataset_id: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """A new import has a version but no inspection and no release decision."""
    local_reader("context", dataset_id)
    summary = capsys.readouterr().out
    assert dataset_id in summary
    assert "Version  -" not in summary
    assert "Modalities  text 1" in summary
    assert "Quality" in summary
    assert "no batch" in summary
    assert "Batch  " not in summary
    assert "Inspection  " not in summary
    assert "missing datasheet" in summary
    assert "Delivery not evaluated" in summary
    assert "RELEASE NOW" not in summary
    assert "\x1b" not in summary


def test_context_requires_and_records_a_local_query_grant(
    db: Database, dataset_id: str, local_reader: Invoke, capsys: pytest.CaptureFixture[str]
) -> None:
    """A failed read exposes nothing and an authorized one records its actual entry."""
    asset = publish(db, AssetRef(asset_id=dataset_id))
    query = AssetUsageQuery(asset_id=asset.id)
    with pytest.raises(AuthorizationError):
        local_reader("context", dataset_id, "--json")
    assert capsys.readouterr().out == ""
    assert list_usage(db, query) == ()

    grant_id = grant(db, asset, "valid", "query")
    local_reader("context", dataset_id, "--json")
    assert DatasetContext.model_validate_json(capsys.readouterr().out).dataset_id == dataset_id
    (usage,) = list_usage(db, query)
    assert (usage.actor, usage.entry, usage.scope) == ("local", "mcp", "query")
    assert usage.grant_id == grant_id


def test_context_review_and_rework_are_independent_of_delivery(
    db: Database, tmp_path: Path, local_reader: Invoke, capsys: pytest.CaptureFixture[str]
) -> None:
    """A batch with repairs has no inspection until reviewers sample it again."""
    report = seed_annotation_qa_demo(db, tmp_path)
    local_reader("context", report.dataset_id, "--lang", "zh")
    summary = capsys.readouterr().out
    assert f"版本 {report.version_id}" in summary
    assert f"质检批次  {report.reworked_batch_id}" in summary
    assert report.initial_batch_id not in summary
    assert "模态  图像 24" in summary
    assert "尚未抽检" in summary
    assert "抽检未通过" not in summary
    assert "返工" in summary
    assert "已修正 19" in summary
    assert "新增 1" in summary
    assert "未评估 0" in summary
    assert "交付资格未评估" in summary
    assert "annotation_quality" in summary
    local_reader("context", report.dataset_id, "--lang", "en")
    summary = capsys.readouterr().out
    assert "not inspected" in summary
    assert "defective" not in summary
    assert "corrected 19" in summary
    assert "unassessed 0" in summary
    assert "Delivery not evaluated" in summary


def test_context_inspection_names_its_batch_and_measured_zeroes(
    local_reader: Invoke,
    dataset_id: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Show references and measured counts without turning acceptance into delivery."""
    inspection = ReviewFacts(
        status="accepted",
        batch_id="batch-1",
        inspection_id="inspection-4",
        suspected_findings=0,
        inspected=1,
        defective=0,
    )

    def read(db: Database, identifier: str, options: GatewayOptions) -> DatasetContext:
        return dataset_context(db, identifier, options).model_copy(
            update={"review": inspection, "gaps": ("missing_datasheet",)}
        )

    monkeypatch.setattr("datakeel.mcp.dataset_context.dataset_context", read)
    local_reader("context", dataset_id)
    summary = capsys.readouterr().out
    assert "Batch  batch-1" in summary
    assert "Inspection  inspection-4" in summary
    assert "inspected 1" in summary
    assert "defective 0" in summary
    assert "Delivery not evaluated" in summary


def test_context_empty_dataset_omits_score(
    db: Database, local_reader: Invoke, capsys: pytest.CaptureFixture[str]
) -> None:
    """An empty manifest has no measured score."""
    empty = import_paths(db, "empty", [])
    local_reader("context", empty.id)
    summary = capsys.readouterr().out
    assert "not scored" in summary
    assert "no files" in summary
    assert "/100" not in summary


@pytest.mark.parametrize("setting", ["", "configured.json"])
def test_context_rejects_protected_mode_before_database_access(
    invoke: Invoke, monkeypatch: pytest.MonkeyPatch, setting: str
) -> None:
    """Even an empty configuration must never fall back to local privileges."""
    monkeypatch.setenv(PROTECTED_CONFIG, setting)
    monkeypatch.setattr(context, "Database", lambda: pytest.fail("unexpected database access"))
    with pytest.raises(ValueError, match=PROTECTED_CONFIG):
        invoke("context", "fixture", "--json")


def test_context_missing_database_does_not_initialize_or_upgrade(
    invoke: Invoke,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The context reader must leave a missing store untouched."""
    monkeypatch.delenv(PROTECTED_CONFIG, raising=False)
    path = tmp_path / "missing.db"
    monkeypatch.setenv("DATAKEEL_DATABASE_URL", f"sqlite:///{path}")
    with pytest.raises(ValidationError, match="Database missing"):
        invoke("context", "fixture", "--json")
    assert not path.exists()
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("args", [(), ("test", "--lang", "unknown")])
def test_context_parser_requires_dataset_and_known_language(args: tuple[str, ...]) -> None:
    """Reject incomplete requests before dispatch."""
    with pytest.raises(SystemExit, match="2"):
        cli.parser().parse_args(["context", *args])
