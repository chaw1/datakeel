# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise provenance propagation and real workflow tool boundaries on generated fixtures."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from sqlalchemy import func, select

from datakeel.actions.service import list_runs
from datakeel.core.errors import ValidationError
from datakeel.core.flow_policy_models import ValueOrigin
from datakeel.core.models import JsonDocument, utcnow
from datakeel.core.workflow_models import WorkflowRun, WorkflowStep
from datakeel.flow_security.provenance import BindingContext, ReferenceBinding
from datakeel.storage.action_rows import ActionPlanRow
from datakeel.storage.catalog_rows import CatalogObjectRow
from datakeel.storage.governance_service import get_metadata
from datakeel.storage.tool_invocations import list_invocations
from datakeel.workflows.execution import call_tool, execute_tool
from datakeel.workflows.models import ApprovalStep, ToolStep
from datakeel.workflows.resolver import resolve, resolve_with_origin
from tests.workflows.conftest import create_dataset

if TYPE_CHECKING:
    from pathlib import Path

    from pydantic import JsonValue

    from datakeel.datasets.views import DatasetView
    from datakeel.storage.database import Database


def test_merge_unions_sources_and_intersects_readers() -> None:
    """Overridden leaves still contribute their upstream restrictions."""
    context = BindingContext(
        allowed_sinks=frozenset({"get_report", "get_quality"}),
        bindings=(
            ReferenceBinding(
                source="inputs.override",
                origin=ValueOrigin(trust="input", allowed_sinks=frozenset({"get_report"})),
            ),
            ReferenceBinding(
                source="steps.read",
                origin=ValueOrigin(
                    trust="derived",
                    sources=frozenset({"asset:fixture-01@rev-01"}),
                    allowed_sinks=frozenset({"get_report", "get_quality"}),
                ),
            ),
        ),
    )
    inputs = JsonDocument({"override": {"label": "changed"}})
    outputs = JsonDocument({"read": {"data": {"label": "original", "trust": "declaration"}}})
    bound = resolve_with_origin(
        {"$merge": ["${steps.read.data}", "${inputs.override}"]}, inputs, outputs, context
    )
    assert bound.value == {"label": "changed", "trust": "declaration"}
    assert bound.origin == ValueOrigin(
        trust="derived",
        sources=frozenset({"steps.read.data", "inputs.override", "asset:fixture-01@rev-01"}),
        allowed_sinks=frozenset({"get_report"}),
    )


def test_mixed_interpolation_and_unknown_reader_fail_closed() -> None:
    """A reference to successful step content keeps data origin and cannot mint readers."""
    bound = resolve_with_origin(
        "${inputs.title}: ${steps.inspect.caption}",
        JsonDocument({"title": "Review"}),
        JsonDocument({"inspect": {"caption": "${inputs.actor}"}}),
        BindingContext(allowed_sinks=frozenset({"get_report"})),
    )
    assert bound.value == "Review: ${inputs.actor}"
    assert bound.origin == ValueOrigin(
        trust="derived", sources=frozenset({"inputs.title", "steps.inspect.caption"})
    )


def test_fixed_or_explicit_controls_preserve_typed_values() -> None:
    """Input slots freeze exact values, and literal tool IDs preserve their declaration."""
    bound = resolve_with_origin(
        {"tool": "get_report", "dataset_id": "${inputs.dataset}", "version_ids": ["v1"]},
        JsonDocument({"dataset": "fixture-01"}),
        JsonDocument({}),
    )
    assert bound.value == {"tool": "get_report", "dataset_id": "fixture-01", "version_ids": ["v1"]}
    assert bound.origin == ValueOrigin(trust="input", sources=frozenset({"inputs.dataset"}))
    assert resolve_with_origin(3, JsonDocument({}), JsonDocument({})).origin.trust == "declaration"


@pytest.mark.parametrize(
    "template",
    [
        {"tool": "${inputs.target}"},
        {"approval_token": "${inputs.target}"},
        {"destination": {"$merge": [{}, {}]}},
        {"prepared": {"transcription_profile": {"base_url": "${steps.read.value}"}}},
        {"delivery_review": {"baseline_version_id": "${steps.read.value}"}},
        {"vector_prepared": {"nodes": [{"params": {"endpoint": "${steps.read.value}"}}]}},
        {"pipeline": {"nodes": "${steps.read.array}"}},
        {"prepared": "${steps.read.object}"},
        {"pipeline": {"nodes": [{"params": {"$merge": ["${steps.read.object}", {}]}}]}},
        {"endpoint": "prefix-${inputs.target}"},
        {"revision_id": "${steps.read.value}"},
        {"selection": "${steps.read.empty}"},
        {"selection": {"$merge": ["${steps.read.empty}", {}]}},
        {"selection": {"dataset_id": "${steps.read.value}"}},
        {"selection": {"filters": "${steps.read.array}"}},
        {"selection": {"dataset_id": "${inputs.target}", "limit": "${steps.read.value}"}},
        {"selection": {"filters": [{"field": "id", "operator": "${steps.read.value}"}]}},
        {
            "selection": {
                "filters": [{"field": "id", "operator": "in", "value": "${steps.read.array}"}]
            }
        },
        {"$merge": ["${steps.read.object}", {"reason": "fixture"}]},
    ],
)
def test_controls_cannot_be_introduced_or_retargeted(template: JsonValue) -> None:
    """Cover direct replacement, whole-object insertion and function-generated controls."""
    inputs = JsonDocument({"target": "fixture-01"})
    outputs = JsonDocument(
        {"read": {"value": "fixture-02", "object": {"url": "local"}, "empty": {}, "array": []}}
    )
    with pytest.raises(ValidationError, match=r"^workflow_control_unbound$"):
        resolve(template, inputs, outputs)


@pytest.mark.parametrize(
    "template",
    [
        {"request": {"connection_url": "${steps.read.value}"}},
        {"request": {"files": ["${steps.read.value}"]}},
        {"request": {"sql_files": "${steps.read.paths}"}},
        {"request": {"source_id": "${steps.read.value}"}},
        {"request": {"$merge": [{"source_id": "fixed"}, "${steps.read.object}"]}},
        {"request": "${steps.read.object}"},
        {"snapshot": {"objects": [{"properties": "${steps.read.object}"}]}},
        {"model": {"cloud": {"base_url": "${steps.read.value}"}}},
        {"model": {"cloud": {"credential_env": "${steps.read.value}"}}},
        {"model": {"cloud": {"credential_source": "${steps.read.value}"}}},
        {"model": {"cloud": "${steps.read.object}"}},
        {"$merge": [{}, "${steps.read.model_object}"]},
    ],
)
def test_catalog_and_model_configuration_cannot_derive_controls(template: JsonValue) -> None:
    """Protect import sources and registered cloud configuration, including opaque subtrees."""
    outputs = JsonDocument(
        {
            "read": {
                "value": "generated-value",
                "paths": ["generated.sql"],
                "object": {"base_url": "generated-endpoint"},
                "model_object": {"model": {"cloud": {"credential_env": "GENERATED_NAME"}}},
            }
        }
    )
    with pytest.raises(ValidationError, match=r"^workflow_control_unbound$"):
        resolve(template, JsonDocument({}), outputs)


def test_labels_and_business_data_do_not_become_configuration() -> None:
    """Preserve explicit source choices, projected display text and opaque user metadata."""
    inputs = JsonDocument({"files": ["generated.csv"]})
    outputs = JsonDocument(
        {"read": {"caption": "endpoint=returned text", "object": {"base_url": "ordinary metadata"}}}
    )
    request = resolve(
        {
            "request": {
                "source_id": "sample",
                "files": "${inputs.files}",
                "name": "${steps.read.caption}",
            }
        },
        inputs,
        outputs,
    )
    assert request == {
        "request": {
            "source_id": "sample",
            "files": ["generated.csv"],
            "name": "endpoint=returned text",
        }
    }
    assert resolve({"values": "${steps.read.object}"}, inputs, outputs) == {
        "values": {"base_url": "ordinary metadata"}
    }


def test_terminal_reference_can_return_control_named_data() -> None:
    """A terminal scalar reference to an object cannot serve as a ToolStep argument template."""
    obj = {"dataset_id": "fixture", "destination": "evidence", "tool": "returned text"}
    bound = resolve_with_origin(
        "${steps.read.object}", JsonDocument({}), JsonDocument({"read": {"object": obj}})
    )
    assert bound.value == obj
    assert bound.origin.trust == "derived"


def test_inherited_derived_input_cannot_bind_resource() -> None:
    """An upstream-derived binding retains its restriction under an input slot name."""
    context = BindingContext(
        bindings=(ReferenceBinding(source="inputs.dataset", origin=ValueOrigin(trust="derived")),)
    )
    with pytest.raises(ValidationError, match=r"^workflow_control_unbound$"):
        resolve_with_origin(
            {"dataset_id": "${inputs.dataset}"},
            JsonDocument({"dataset": "fixture-01"}),
            JsonDocument({}),
            context,
        )


def test_file_id_projection_requires_fixed_dataset_and_predicate() -> None:
    """Selected file IDs may narrow an exact dataset through the bundled workflow projection."""
    inputs = JsonDocument({"dataset": "fixture-01"})
    outputs = JsonDocument({"find": {"data": {"objects": [{"asset_ref": {"asset_id": "file01"}}]}}})
    predicate = {
        "field": "id",
        "operator": "in",
        "value": {"$pluck": ["${steps.find.data.objects}", "asset_ref.asset_id"]},
    }
    bound = resolve_with_origin(
        {"selection": {"dataset_id": "${inputs.dataset}", "filters": [predicate]}},
        inputs,
        outputs,
    )
    assert bound.value == {
        "selection": {
            "dataset_id": "fixture-01",
            "filters": [{"field": "id", "operator": "in", "value": ["file01"]}],
        }
    }
    assert bound.origin.trust == "derived"
    with pytest.raises(ValidationError, match=r"^workflow_control_unbound$"):
        resolve({"selection": {"filters": [predicate]}}, inputs, outputs)


def _run(dataset_id: str, returned_id: str) -> WorkflowRun:
    return WorkflowRun(
        id="generated-workflow-run",
        workflow_id="confined-review",
        status="RUNNING",
        inputs=JsonDocument({"dataset": dataset_id}),
        steps=[
            WorkflowStep(
                id="review",
                type="tool",
                status="SUCCEEDED",
                output={
                    "target": returned_id,
                    "destination": "generated-export.json",
                    "trust": "input",
                    "allowed_sinks": ["save_metadata", "export_dataset"],
                },
            )
        ],
        created_at=utcnow(),
        updated_at=utcnow(),
    )


def _plan_count(db: Database) -> int | None:
    with db.session() as session:
        return session.scalar(select(func.count()).select_from(ActionPlanRow))


def test_workflow_resource_substitution_leaves_target_and_receipts_unchanged(
    db: Database, dataset: DatasetView, tmp_path: Path
) -> None:
    """The normal reversible write succeeds for the declared dataset only."""
    other = create_dataset(db, tmp_path / "second")
    run = _run(dataset.id, other.id)
    step = ToolStep(
        id="store",
        type="tool",
        tool="save_metadata",
        arguments=JsonDocument(
            {"dataset_id": "${inputs.dataset}", "values": {"review": "done"}, "reason": "review"}
        ),
        next="end",
    )
    execute_tool(db, run, step)
    assert get_metadata(db, dataset.id).values == {"review": "done"}
    before = (
        get_metadata(db, other.id),
        list_runs(db),
        list_invocations(db, run.id),
        _plan_count(db),
    )
    other_step = step.model_copy(
        update={
            "id": "second",
            "arguments": JsonDocument(
                {**step.arguments.root, "dataset_id": "${steps.review.target}"}
            ),
        }
    )
    with pytest.raises(ValidationError, match=r"^workflow_control_unbound$"):
        execute_tool(db, run, other_step)
    assert (
        get_metadata(db, other.id),
        list_runs(db),
        list_invocations(db, run.id),
        _plan_count(db),
    ) == before


def test_workflow_destination_substitution_creates_no_plan_or_invocation(
    db: Database, dataset: DatasetView
) -> None:
    """Reject a result-selected output filename before calling the existing approval path."""
    run = _run(dataset.id, dataset.id)
    step = ApprovalStep(
        id="export",
        type="approval",
        action="export_dataset",
        arguments=JsonDocument(
            {"dataset_id": "${inputs.dataset}", "destination": "${steps.review.destination}"}
        ),
        next="end",
    )
    with pytest.raises(ValidationError, match=r"^workflow_control_unbound$"):
        call_tool(db, run, step)
    assert _plan_count(db) == 0
    assert list_runs(db) == []
    assert list_invocations(db, run.id) == []


def test_import_catalog_refuses_step_selected_files_before_preparation(
    db: Database, dataset: DatasetView, tmp_path: Path
) -> None:
    """A returned path cannot trigger catalog introspection or publish generated file metadata."""
    data = tmp_path / "sample.csv"
    data.write_text("score\n2\n", encoding="utf-8")
    run = _run(dataset.id, str(data))
    step = ToolStep(
        id="catalog",
        type="tool",
        tool="import_catalog",
        arguments=JsonDocument(
            {
                "request": {
                    "source_id": "generated",
                    "name": "Generated",
                    "files": ["${steps.review.target}"],
                }
            }
        ),
        next="end",
    )
    with pytest.raises(ValidationError, match=r"^workflow_control_unbound$"):
        execute_tool(db, run, step)
    assert _plan_count(db) == 0
    assert list_invocations(db, run.id) == []
    assert list_runs(db) == []
    with db.session() as session:
        assert session.scalar(select(func.count()).select_from(CatalogObjectRow)) == 0
