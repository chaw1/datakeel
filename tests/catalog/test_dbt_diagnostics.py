# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Keep the bounded dbt diagnostic report stable across repeated and reordered imports."""

import pytest

from datakeel.catalog.importers.dbt import prepare_dbt
from datakeel.catalog.importers.dbt_diagnostics import MetricIssue
from datakeel.core.metadata_imports import DbtImportRequest, MetadataImportBatch, MetricDraft
from datakeel.core.models import JsonDocument


def _batch(identities: list[str]) -> MetadataImportBatch:
    request = DbtImportRequest(
        source_id="shop",
        catalog=JsonDocument({}),
        manifest=JsonDocument(
            {
                "metadata": {
                    "dbt_schema_version": "https://schemas.getdbt.com/dbt/manifest/v12.json"
                },
                "semantic_models": {
                    "semantic_model.shop.orders": {
                        "unique_id": "semantic_model.shop.orders",
                        "resource_type": "semantic_model",
                        "name": "Orders",
                    }
                },
                "metrics": {
                    identity: {
                        "name": "Margin",
                        "unique_id": identity,
                        "resource_type": "metric",
                        "type": "ratio",
                    }
                    for identity in identities
                },
            }
        ),
    )
    return prepare_dbt(request)


@pytest.mark.parametrize("total", [0, 100, 107])
def test_diagnostics_when_reordered_select_the_same_metrics_and_count_overflow(total: int) -> None:
    """Count only unsupported metrics and keep all drafts even if the report fills up."""
    identities = [f"metric.shop.margin_{index:03d}" for index in range(total)]
    batch = _batch(identities)
    assert batch.notes == _batch(list(reversed(identities))).notes
    assert len(batch.snapshot.objects) == total + 2  # The source and supporting semantic model.
    diagnostics = batch.notes[:100]
    assert len(diagnostics) == min(total, 100)
    for identity, note in zip(identities[:100], diagnostics, strict=True):
        assert note.startswith(f"dbt metric {identity} [unsupported_metric_type] ")
        assert len(note) <= 512
    expected_summary = (f"Omitted {total - 100} additional dbt metric diagnostics.",)
    assert batch.notes[100:] == (expected_summary if total > 100 else ())


def test_long_metric_identities_keep_distinct_notes_complete_repairs_and_full_raw_ids() -> None:
    """Two long IDs with the same prefix can still be distinguished after abbreviation."""
    prefix = "metric.shop." + "margin_" * 100
    identities = [prefix + "first", prefix + "second"]
    batch = _batch(identities)
    assert batch.notes == tuple(_batch([identity]).notes[0] for identity in identities)
    assert len(set(batch.notes)) == len(identities)
    (short_note,) = _batch(["metric.shop.margin"]).notes
    repair = short_note.removeprefix("dbt metric metric.shop.margin ")
    assert repair.startswith("[unsupported_metric_type] ")
    assert all(len(note) <= 512 and note.endswith(repair) for note in batch.notes)
    drafts = {
        item.asset_ref.asset_id: MetricDraft.model_validate(item.properties.root)
        for item in batch.snapshot.objects
        if item.asset_ref.asset_type == "metric_draft"
    }
    for identity in identities:
        draft = drafts[f"shop/dbt-draft/{identity}"]
        assert draft.unique_id == draft.raw.root["unique_id"] == identity
        assert draft.status == "draft"
        assert draft.definition is None


def test_diagnostic_identity_escapes_whitespace_and_code_delimiters() -> None:
    """Keep the metric identity distinct from the reason even when the raw ID has punctuation."""
    (note,) = _batch(["metric.shop.margin\n[other]#"]).notes
    assert note.startswith(
        "dbt metric metric.shop.margin%0A%5Bother%5D%23 [unsupported_metric_type] "
    )
    assert len(note.splitlines()) == 1


def test_long_id_when_blocker_changes_remains_identical_and_leaves_room_for_each_repair() -> None:
    """Every reason can use its complete repair text beside the same long metric identity."""
    long_id = "metric.shop." + "x" * 600
    identities: set[str] = set()
    for issue in MetricIssue:
        note = issue.note(long_id)
        identity, _, repair = note.partition(f" [{issue.name.lower()}] ")
        identities.add(identity)
        assert repair == issue.value
        assert len(note) <= 512
    assert len(identities) == 1
