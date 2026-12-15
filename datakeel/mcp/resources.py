# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Register typed, read-only resource directories and dataset summary templates."""

import json

from fastmcp import FastMCP

from datakeel.core.data_asset_models import AccessContext
from datakeel.core.errors import AuthorizationError
from datakeel.core.models import AssetRef, JsonDocument
from datakeel.dataset_store.dataset_service import get_dataset, list_datasets, list_versions
from datakeel.delegation.loader import list_agents
from datakeel.mcp.dataset_context import dataset_context
from datakeel.mcp.evidence_resource import register_evidence_resource
from datakeel.mcp.observation_models import PendingPlansParams
from datakeel.mcp.observations import pending_plans, workflow_listing
from datakeel.mcp.options import GatewayOptions
from datakeel.mcp.resource_models import (
    DatasetCard,
    DatasetsResource,
    DatasetSummary,
    DatasheetSummary,
    VersionSummary,
)
from datakeel.memory.service import list_memories
from datakeel.ontology.functions import invoke_function
from datakeel.ontology.tool_refs import extract_refs
from datakeel.quality.models import QualityView
from datakeel.storage.data_asset_access import require_access, skip_protected
from datakeel.storage.database import Database
from datakeel.storage.datasheet_store import list_documents

DIRECTORY_LIMIT = 100


def dataset_listing(db: Database, dataset_id: str | None = None) -> DatasetsResource:
    """Use existing grant-filtered reads; a scoped directory never lists other datasets."""
    access = AccessContext(actor="local", entry="mcp", scope="query")
    if dataset_id is not None:
        require_access(db, (AssetRef(asset_id=dataset_id),), access)
        item = get_dataset(db, dataset_id)
        cards = (DatasetCard(id=item.id, name=item.name, file_count=item.file_count),)
    else:
        items = list_datasets(db)
        skipped = skip_protected(
            db,
            [
                (item.id, (AssetRef(asset_id=item.id), *extract_refs(item.model_dump(mode="json"))))
                for item in items
            ],
            access,
        )
        hidden: set[str] = set(skipped.ids) if skipped else set()
        cards = tuple(
            DatasetCard(id=item.id, name=item.name, file_count=item.file_count)
            for item in items
            if item.id not in hidden
        )
    return DatasetsResource(
        datasets=cards[:DIRECTORY_LIMIT], total=len(cards), truncated=len(cards) > DIRECTORY_LIMIT
    )


def dataset_summary(db: Database, dataset_id: str) -> DatasetSummary:
    """Read authorized facts through typed adapters; never materialize raw objects."""
    access = AccessContext(actor="local", entry="mcp", scope="query")
    card = dataset_listing(db, dataset_id).datasets[0]
    quality = invoke_function(
        db, "get_quality", JsonDocument({"dataset_id": dataset_id}), access=access
    )
    lineage = invoke_function(
        db, "get_lineage", JsonDocument({"asset_id": dataset_id, "depth": 1}), access=access
    )
    versions = list_versions(db, dataset_id, access=access)
    documents = list_documents(db, dataset_id)
    for document in documents:
        require_access(
            db,
            (
                *extract_refs(document.model_dump(mode="json")),
                AssetRef(asset_id=dataset_id, version=document.version_id),
            ),
            access,
        )
    graph = lineage.data if isinstance(lineage.data, dict) else {}
    nodes, edges = graph.get("nodes", []), graph.get("edges", [])
    return DatasetSummary(
        dataset=card,
        quality=QualityView.model_validate(quality.data),
        versions=tuple(
            VersionSummary(id=item.id, created_at=item.created_at, file_count=item.file_count)
            for item in versions[-20:]
        ),
        version_count=len(versions),
        lineage_nodes=len(nodes) if isinstance(nodes, list) else 0,
        lineage_edges=len(edges) if isinstance(edges, list) else 0,
        lineage_depth=1,
        datasheets=tuple(
            DatasheetSummary(
                id=item.id,
                version_id=item.version_id,
                created_at=item.created_at,
                published=item.published,
                stale=item.stale,
                language=item.language,
            )
            for item in documents[:20]
        ),
        datasheet_count=len(documents),
    )


def register_resources(server: FastMCP, db: Database, options: GatewayOptions) -> None:
    """Keep legacy URIs and add domain resources with the same configured dataset scope."""
    register_evidence_resource(server, db, options)

    @server.resource("datakeel://agents", mime_type="application/json")
    def agents_resource() -> str:
        """List bundled specialist contracts without running them."""
        return json.dumps([item.model_dump(mode="json") for item in list_agents()])

    @server.resource("datakeel://memories", mime_type="application/json")
    def memories_resource() -> str:
        """Read visible memories without reinforcing them."""
        entries = list_memories(db, dataset_id=options.dataset_id)
        return json.dumps(
            [
                item.model_dump(mode="json")
                for item in entries
                if options.dataset_id is None or item.dataset_id == options.dataset_id
            ]
        )

    @server.resource("datakeel://datasets", mime_type="application/json")
    def datasets_resource() -> str:
        """Navigate a bounded directory of authorized datasets."""
        return dataset_listing(db, options.dataset_id).model_dump_json()

    @server.resource("datakeel://datasets/{dataset_id}/context", mime_type="application/json")
    def context_resource(dataset_id: str) -> str:
        """Read compact version-bound facts, review gaps and available follow-up reads."""
        return dataset_context(db, dataset_id, options).model_dump_json()

    @server.resource("datakeel://datasets/{dataset_id}/summary", mime_type="application/json")
    def summary_resource(dataset_id: str) -> str:
        """Read quality, version, lineage and documentation summaries."""
        if options.dataset_id is not None and dataset_id != options.dataset_id:
            msg = "Resource is outside the gateway dataset scope"
            raise AuthorizationError(msg)
        return dataset_summary(db, dataset_id).model_dump_json()

    @server.resource("datakeel://workflows", mime_type="application/json")
    def workflows_resource() -> str:
        """Read checked workflow declarations without starting a run."""
        return workflow_listing(options.dataset_id).model_dump_json()

    @server.resource("datakeel://approvals/pending", mime_type="application/json")
    def approvals_resource() -> str:
        """Read the first bounded page of active human approval requests."""
        return pending_plans(
            db,
            PendingPlansParams(dataset_id=options.dataset_id),
            AccessContext(actor="local", entry="mcp", scope="query"),
        ).model_dump_json()
