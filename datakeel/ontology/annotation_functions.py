# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Expose persisted annotation quality through a strictly read-only tool."""

from datakeel.core.annotation_precedents import AnnotationPrecedentsParams
from datakeel.core.models import AssetRef, JsonDocument
from datakeel.ontology.annotation_parameters import AnnotationQualityParams
from datakeel.ontology.models import FunctionResult
from datakeel.storage.annotation_store import get_annotation_quality, read_precedents
from datakeel.storage.database import Database


def invoke_annotation_quality(db: Database, arguments: JsonDocument) -> FunctionResult:
    """Read saved metrics, suspicions, inspections and rework without executing an action."""
    params = AnnotationQualityParams.model_validate(arguments.root)
    overview = get_annotation_quality(db, params.dataset_id, params.version_id)
    return FunctionResult(
        function="annotation_quality",
        asset_refs=[
            AssetRef(asset_type="dataset", asset_id=params.dataset_id, version=params.version_id)
        ],
        data=overview.model_dump(mode="json"),
    )


def invoke_annotation_precedents(db: Database, arguments: JsonDocument) -> FunctionResult:
    """Attribute every contributing sample, including contrary evidence outside the display cap."""
    params = AnnotationPrecedentsParams.model_validate(arguments.root)
    result, files = read_precedents(db, params)
    refs = [AssetRef(asset_id=params.dataset_id, version=result.version_id)]
    refs.extend(
        AssetRef(asset_type="file", asset_id=sample, version=result.version_id) for sample in files
    )
    return FunctionResult(
        function="annotation_precedents", asset_refs=refs, data=result.model_dump(mode="json")
    )
