# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Project the authorized evidence query into small, version-pinned MCP resource links."""

from typing import Annotated, Literal

from fastmcp.tools import ToolResult
from mcp_types import ResourceLink, TextContent
from pydantic import Field

from datakeel.core.data_asset_models import AccessContext
from datakeel.core.errors import AuthorizationError
from datakeel.core.evidence_models import AssertionStatus, EvidenceValue, Presence
from datakeel.core.models import AssetRef, BoundaryModel, JsonDocument
from datakeel.evidence.query_models import EvidenceQuery, EvidenceQueryResult, EvidenceSample
from datakeel.mcp.evidence_resource import (
    EvidenceManifest,
    check_related_scope,
    evidence_detail_refs,
    evidence_manifest,
    source_version_refs,
)
from datakeel.mcp.evidence_uri import evidence_uri
from datakeel.mcp.options import GatewayOptions
from datakeel.ontology.functions import invoke_function
from datakeel.ontology.tool_models import ToolCallContext, ToolOutcome
from datakeel.storage.data_asset_access import require_access
from datakeel.storage.database import Database

PAGE_SIZE = 20
_DatasetID = Annotated[str, Field(min_length=1, max_length=128)]


class EvidenceRefPagination(BoundaryModel):
    """Page by the final asset ID from the preceding response."""

    cursor: str | None = Field(default=None, min_length=1, max_length=128)
    page_size: int = Field(default=PAGE_SIZE, ge=1, le=PAGE_SIZE, strict=True)


class FindEvidenceRefsParams(EvidenceRefPagination):
    """Discover evidence within one authorized dataset."""

    dataset_id: _DatasetID


class ScopedEvidenceRefsParams(EvidenceRefPagination):
    """Use the server-selected dataset when the caller omits it."""

    dataset_id: _DatasetID | None = None


class EvidenceRefCard(BoundaryModel):
    """Summarize only assertion states visible to the query and the pinned identity."""

    dataset_id: str
    asset_id: str
    source_version: str
    evidence_states: tuple[Presence, ...]
    assertion_statuses: tuple[AssertionStatus, ...]
    quality: float = Field(ge=0, le=100)
    split: Literal["train", "val", "test"] | None
    uri: str


class EvidenceRefPage(BoundaryModel):
    """Preserve the query's selection total, cursor and selection-limit truncation."""

    cards: tuple[EvidenceRefCard, ...] = Field(max_length=PAGE_SIZE)
    total: int = Field(ge=0)
    next_cursor: str | None
    truncated: bool


def _card(sample: EvidenceSample, dataset_id: str, manifest: EvidenceManifest) -> EvidenceRefCard:
    ref = sample.asset_ref
    if (
        sample.dataset_id != dataset_id
        or ref.version != sample.source_version
        or sample.source_version != manifest.source_version
        or ref.asset_id not in manifest.splits
    ):
        msg = "Evidence reference does not belong to the requested dataset and version"
        raise AuthorizationError(msg)
    return EvidenceRefCard(
        dataset_id=sample.dataset_id,
        asset_id=ref.asset_id,
        source_version=sample.source_version,
        evidence_states=tuple(
            sorted(
                {
                    assertion.object.value
                    for assertion in sample.assertions
                    if isinstance(assertion.object, EvidenceValue)
                }
            )
        ),
        assertion_statuses=tuple(sorted({assertion.status for assertion in sample.assertions})),
        quality=sample.quality_score,
        split=manifest.splits[ref.asset_id],
        uri=evidence_uri(sample.dataset_id, sample.source_version, ref.asset_id),
    )


def find_evidence_refs(
    db: Database, arguments: JsonDocument, context: ToolCallContext, options: GatewayOptions
) -> ToolOutcome:
    """Reuse the domain's grant checks, usage recording, selection and pagination."""
    params = FindEvidenceRefsParams.model_validate(arguments.root)
    access = AccessContext(actor=context.actor, entry="mcp", scope="query")
    dataset_ref = AssetRef(asset_id=params.dataset_id)
    require_access(db, (dataset_ref,), access, record=False)
    manifest = evidence_manifest(db, params.dataset_id)
    query = EvidenceQuery(
        dataset_id=params.dataset_id,
        version_ids=[manifest.source_version],
        cursor=params.cursor,
        page_size=params.page_size,
    )
    result = invoke_function(
        db,
        "query_evidence",
        JsonDocument.model_validate(query.model_dump(mode="json", exclude_unset=True)),
        access=access,
    )
    selected = EvidenceQueryResult.model_validate(result.data)
    refs = tuple(
        dict.fromkeys(ref for item in selected.items for ref in evidence_detail_refs(item))
    )
    require_access(db, source_version_refs(refs), access, record=False)
    if options.dataset_id is not None:
        check_related_scope(db, options.dataset_id, manifest, refs)
    page = EvidenceRefPage(
        cards=tuple(_card(item, params.dataset_id, manifest) for item in selected.items),
        total=selected.total,
        next_cursor=selected.next_cursor,
        truncated=selected.truncated,
    )
    return ToolOutcome(
        name="find_evidence_refs",
        status="SUCCEEDED",
        asset_refs=[
            dataset_ref,
            *(
                AssetRef(asset_type="file", asset_id=card.asset_id, version=card.source_version)
                for card in page.cards
            ),
        ],
        content=JsonDocument.model_validate(page.model_dump(mode="json")),
    )


def evidence_ref_result(outcome: ToolOutcome) -> ToolResult:
    """Return an MCP link per card and one compact, equivalent JSON fallback."""
    if outcome.status == "FAILED":
        return evidence_ref_error(outcome.invocation_id)
    page = EvidenceRefPage.model_validate(outcome.content.root)
    return ToolResult(
        content=[
            TextContent(type="text", text=page.model_dump_json()),
            *(
                ResourceLink(name=card.asset_id, uri=card.uri, mime_type="application/json")
                for card in page.cards
            ),
        ],
        structured_content=page.model_dump(mode="json"),
    )


def evidence_ref_error(invocation_id: str | None = None) -> ToolResult:
    """Keep validation payloads and storage exception details out of protocol results."""
    message = (
        "Evidence discovery failed. Check the dataset, gateway scope, query grant "
        "and page parameters (page_size 1 to 20)."
    )
    if invocation_id:
        message += f" Audit ID: {invocation_id}."
    return ToolResult(content=message, is_error=True)
