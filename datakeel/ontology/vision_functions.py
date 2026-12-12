# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Resolve controlled image identities through the existing query and download policies."""

from datakeel.core.data_asset_models import AccessContext
from datakeel.core.models import AssetRef
from datakeel.core.vision_crop_models import (
    CropReviewError,
    CropReviewEvidence,
    CropReviewInspection,
    InspectImageCropsParams,
)
from datakeel.core.vision_models import (
    ImageBlock,
    ImageInspection,
    ImageSampleEvidence,
    InspectImageSamplesParams,
)
from datakeel.dataset_store.dataset_service import resolve_download
from datakeel.datasets.views import DownloadView
from datakeel.http.vision_blocks import inspect_thumbnail
from datakeel.http.vision_review_sheets import decode_authorized_image, render_crop_sheet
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


def inspect_image_crops(
    db: Database, params: InspectImageCropsParams, access: AccessContext
) -> FunctionResult:
    """Render up to four native-resolution review sheets for one owned image."""
    file_ref = AssetRef(asset_type="file", asset_id=params.file_id)
    refs = [AssetRef(asset_id=params.dataset_id), file_ref]
    require_access(db, tuple(refs), access, record=False)
    require_access(
        db,
        tuple(refs),
        access.model_copy(update={"entry": "download", "scope": "download"}),
        record=False,
    )
    download = _download(db, params.dataset_id, params.file_id, access)
    if download is None:
        normalized, decode_error = None, "image_unavailable"
    else:
        normalized, decode_error = decode_authorized_image(download.path)
    boxes = params.boxes if params.mode == "side_by_side" else ()
    polygons = params.polygons if params.mode == "side_by_side" else ()
    rendered: list[tuple[CropReviewEvidence, ImageBlock | None]] = []
    if normalized is None:
        error_code: CropReviewError = (
            "image_limit_exceeded"
            if decode_error == "image_limit_exceeded"
            else "image_decode_error"
            if decode_error == "image_decode_error"
            else "image_unavailable"
        )
        rendered = [
            (CropReviewEvidence(asset_ref=file_ref, crop=crop, error=error_code), None)
            for crop in params.crops
        ]
    else:
        rendered = [
            render_crop_sheet(normalized, file_ref, crop, params.mode, boxes, polygons)
            for crop in params.crops
        ]
    inspection = CropReviewInspection(
        dataset_id=params.dataset_id,
        file_id=params.file_id,
        mode=params.mode,
        boxes=boxes,
        polygons=polygons,
        crops=tuple(item for item, _ in rendered),
    )
    images: tuple[ImageBlock, ...] = tuple(block for _, block in rendered if block is not None)
    return FunctionResult(
        function="inspect_image_crops",
        asset_refs=refs,
        data=inspection.model_dump(mode="json"),
        images=images,
    )
