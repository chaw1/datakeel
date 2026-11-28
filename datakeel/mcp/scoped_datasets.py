# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Keep dataset discovery narrowed even when clients call the legacy list tool."""

from time import perf_counter

from pydantic import ValidationError

from datakeel.actions.policy import digest
from datakeel.core.errors import DatakeelError
from datakeel.core.models import AssetRef, JsonDocument
from datakeel.mcp.observation_models import ObservationParams
from datakeel.mcp.resources import dataset_listing
from datakeel.ontology.parameters import ListDatasetsParams
from datakeel.ontology.tool_models import ToolCallContext, ToolInvocationStart, ToolOutcome
from datakeel.storage.database import Database
from datakeel.storage.tool_invocations import begin_invocation, finish_invocation


class ScopedDatasetsParams(ObservationParams, ListDatasetsParams):
    """Add the gateway-injected dataset identity to the legacy bounded list contract."""


def invoke_scoped_datasets(
    db: Database, arguments: JsonDocument, context: ToolCallContext
) -> ToolOutcome:
    """Audit a scoped directory read without first listing unrelated datasets."""
    started = perf_counter()
    identifier = begin_invocation(
        db,
        ToolInvocationStart(
            name="list_datasets",
            arguments_digest=digest(arguments.root),
            argument_keys=sorted(arguments.root),
            context=context,
            asset_refs=[],
        ),
    )
    try:
        params = ScopedDatasetsParams.model_validate(arguments.root)
        directory = dataset_listing(db, params.dataset_id)
        outcome = ToolOutcome(
            name="list_datasets",
            status="SUCCEEDED",
            asset_refs=[AssetRef(asset_id=item.id) for item in directory.datasets],
            content=JsonDocument(
                {
                    "function": "list_datasets",
                    "data": [
                        item.model_dump(mode="json") for item in directory.datasets[: params.limit]
                    ],
                }
            ),
        )
    except (DatakeelError, ValidationError) as error:
        outcome = ToolOutcome(name="list_datasets", status="FAILED", error=str(error))
    except Exception as error:
        finish_invocation(
            db,
            ToolOutcome(
                name="list_datasets",
                status="FAILED",
                error=f"{type(error).__name__}: {error}",
                invocation_id=identifier,
            ),
            (perf_counter() - started) * 1000,
        )
        raise
    result = outcome.model_copy(update={"invocation_id": identifier})
    finish_invocation(db, result, (perf_counter() - started) * 1000)
    return result
