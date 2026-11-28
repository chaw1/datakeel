# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Enforce discovery restrictions on direct calls and audit rejected attempts."""

from collections.abc import Sequence

from pydantic import JsonValue

from datakeel.actions.policy import digest
from datakeel.core.agent_models import ToolDefinition
from datakeel.core.errors import AuthorizationError
from datakeel.core.models import JsonDocument
from datakeel.mcp.options import OBSERVATION_TOOLS, SELECTION_TOOLS, GatewayOptions
from datakeel.ontology.tool_models import ToolCallContext, ToolInvocationStart, ToolOutcome
from datakeel.storage.database import Database
from datakeel.storage.tool_invocations import begin_invocation, finish_invocation


def scoped_arguments(
    name: str, arguments: JsonDocument, catalog: Sequence[ToolDefinition], options: GatewayOptions
) -> JsonDocument:
    """Fail closed for hidden tools and bind supported requests to the configured dataset."""
    if name not in {item.name for item in catalog} or not options.allows(name):
        msg = (
            f"{name} is unavailable in this gateway. Plans must be approved or rejected by a "
            "person in the Web UI or CLI."
        )
        raise AuthorizationError(msg)
    dataset_id = options.dataset_id
    if dataset_id is None or name == "tool_search":
        return arguments
    values = dict(arguments.root)
    if name in SELECTION_TOOLS:
        selection = values.get("selection", {})
        if not isinstance(selection, dict):
            return arguments  # Domain validation records the invalid selection.
        values["selection"] = _bind_dataset(selection, dataset_id)
    elif name == "list_datasets":
        values = _bind_dataset(values, dataset_id)
    elif name in OBSERVATION_TOOLS or options.allows(name):
        values = _bind_dataset(values, dataset_id)
        if name == "search_memories":
            values["include_global"] = False
    return JsonDocument(values)


def _bind_dataset(values: dict[str, JsonValue], dataset_id: str) -> dict[str, JsonValue]:
    supplied = values.get("dataset_id")
    if supplied is not None and supplied != dataset_id:
        msg = "Request is outside the gateway dataset scope"
        raise AuthorizationError(msg)
    return {**values, "dataset_id": dataset_id}


def rejected_call(
    db: Database, name: str, arguments: JsonDocument, context: ToolCallContext, error: str
) -> ToolOutcome:
    """Persist a denied direct invocation without passing it to a domain handler."""
    identifier = begin_invocation(
        db,
        ToolInvocationStart(
            name=name,
            arguments_digest=digest(arguments.root),
            argument_keys=sorted(arguments.root),
            context=context,
            asset_refs=[],
        ),
    )
    outcome = ToolOutcome(name=name, status="FAILED", error=error, invocation_id=identifier)
    finish_invocation(db, outcome, 0)
    return outcome
