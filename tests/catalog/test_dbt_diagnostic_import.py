# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Verify dbt compatibility reports against isolated, persisted fleet imports."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from datakeel.catalog.importers.dbt import prepare_dbt
from datakeel.catalog.metadata_service import import_dbt
from datakeel.core.catalog_canonical import document_hash, object_content
from datakeel.core.errors import ValidationError
from datakeel.core.metadata_imports import DbtImportRequest, MetricDraft
from datakeel.core.models import JsonDocument
from datakeel.dataset_store.events import all_events
from datakeel.dataset_store.metadata_store import publish_metadata
from datakeel.storage.catalog_queries import get_object

if TYPE_CHECKING:
    from datakeel.storage.database import Database

_FIXTURES = Path(__file__).parents[1] / "fixtures" / "dbt-fleet" / "v12"
_METRIC = "metric.fleet.long_trip_count"


def _fleet() -> DbtImportRequest:
    return DbtImportRequest(
        source_id="fleet",
        manifest=JsonDocument.model_validate_json((_FIXTURES / "manifest.json").read_bytes()),
        catalog=JsonDocument.model_validate_json((_FIXTURES / "catalog.json").read_bytes()),
    )


def test_dbt_when_catalog_omitted_keeps_metric_diagnostic_across_replays(db: Database) -> None:
    """Only the filtered fleet metric needs repair, even when columns come from a prior import."""
    request = _fleet()
    full = import_dbt(db, request)
    (diagnostic,) = full.notes
    assert f"{_METRIC} [unsupported_filter]" in diagnostic
    assert full.drafts == 3
    retained_request = request.model_copy(update={"catalog": None})
    retained = import_dbt(db, retained_request)
    assert retained.retained_columns > 0
    assert len(retained.notes) == 2
    assert diagnostic in retained.notes
    assert any(f"kept {retained.retained_columns} columns" in note for note in retained.notes)
    assert retained.event_id is None
    assert retained.snapshot_version == full.snapshot_version
    assert retained.unchanged == full.object_count
    assert import_dbt(db, retained_request) == retained


def test_dbt_when_only_diagnostics_added_reuses_existing_snapshot(db: Database) -> None:
    """Upgrading an import from a report without notes leaves draft provenance intact."""
    request = _fleet()
    batch = prepare_dbt(request)
    draft_id = f"fleet/dbt-draft/{_METRIC}"
    item = next(item for item in batch.snapshot.objects if item.asset_ref.asset_id == draft_id)
    # Canonical content of this unconvertible draft from the pre-diagnostics importer.
    assert document_hash(object_content(item)) == (
        "b5f86eda9388c541bf0f28b71cfa1346262910b0ab8db24d4d5f7662f8255f61"
    )
    original = publish_metadata(db, batch.model_copy(update={"notes": ()}))
    before = MetricDraft.model_validate(get_object(db, draft_id).properties.root)
    assert before.source_fingerprint
    assert before.definition is None
    assert before.status == "draft"
    upgraded = import_dbt(db, request)
    assert batch.notes
    assert upgraded.notes == batch.notes
    assert upgraded.event_id is None
    assert upgraded.snapshot_version == original.snapshot_version
    assert (upgraded.new, upgraded.changed, upgraded.deleted) == (0, 0, 0)
    assert upgraded.unchanged == original.object_count
    assert MetricDraft.model_validate(get_object(db, draft_id).properties.root) == before
    with db.session() as session:
        assert [event.event_id for event in all_events(session)] == [original.event_id]


@pytest.mark.parametrize("with_catalog", [False, True])
def test_dbt_when_manifest_version_unknown_rejects_before_publication(
    db: Database, *, with_catalog: bool
) -> None:
    """Neither publication path records any facts for an unsupported manifest schema."""
    request = _fleet()
    request.manifest.root["metadata"] = {
        "dbt_schema_version": "https://schemas.getdbt.com/dbt/manifest/v13.json"
    }
    if not with_catalog:
        request = request.model_copy(update={"catalog": None})
    with pytest.raises(ValidationError, match="Unsupported dbt manifest version"):
        import_dbt(db, request)
    with db.session() as session:
        assert not all_events(session)
