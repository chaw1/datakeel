# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Resolve controlled image identities through the existing query and download policies."""

from datakeel.core.data_asset_models import AccessContext
from datakeel.core.models import AssetRef
from datakeel.core.vision_models import (
    ImageBlock,
    ImageInspection,
    ImageSampleEvidence,
    InspectImageSamplesParams,
)
from datakeel.dataset_store.dataset_service import resolve_download
from datakeel.datasets.views import DownloadView
from datakeel.http.vision_blocks import inspect_thumbnail
from datakeel.ontology.models import FunctionResult
from datakeel.storage.data_asset_access import require_access
from datakeel.storage.database import Database


def _download(
    db: Database, dataset_id: str, file_id: str, access: AccessContext
) -> DownloadView | None:
    try:
        return resolve_download(db, dataset_id, file_id, access=access)
    except OSError:
        # Missing objects contain private object keys in OS exceptions; expose no raw error.
        return None


def inspect_image_samples(
    db: Database, params: InspectImageSamplesParams, access: AccessContext
) -> FunctionResult:
    """Read at most four owned objects; never accept a path or expose private object keys."""
    refs = [AssetRef(asset_id=params.dataset_id)] + [
        AssetRef(asset_type="file", asset_id=file_id) for file_id in params.file_ids
    ]
    require_access(db, tuple(refs), access, record=False)
    require_access(
        db,
        tuple(refs),
        access.model_copy(update={"entry": "download", "scope": "download"}),
        record=False,
    )
    downloads = [_download(db, params.dataset_id, file_id, access) for file_id in params.file_ids]
    inspected = [
        inspect_thumbnail(download.path, ref)
        if download is not None
        else (ImageSampleEvidence(asset_ref=ref, error="image_unavailable"), None)
        for download, ref in zip(downloads, refs[1:], strict=True)
    ]
    evidence = ImageInspection(dataset_id=params.dataset_id, samples=tuple(e for e, _ in inspected))
    images: tuple[ImageBlock, ...] = tuple(block for _, block in inspected if block is not None)
    return FunctionResult(
        function="inspect_image_samples",
        asset_refs=refs,
        data=evidence.model_dump(mode="json"),
        images=images,
    )
