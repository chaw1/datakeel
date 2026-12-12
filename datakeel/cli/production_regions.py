# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Build a portable local selection request from authorized production originals."""

from __future__ import annotations

from collections.abc import Callable
from hashlib import sha256
from io import BytesIO
from typing import TYPE_CHECKING

from PIL import Image, ImageOps
from rich.console import Console

from datakeel.annotation_qa.region_appearance import (
    appearance_digest,
    encode_appearance,
    visible_rgb,
)
from datakeel.core.data_asset_models import AccessContext
from datakeel.core.errors import DatakeelError, ValidationError
from datakeel.core.hard_example_models import (
    HardExampleRequest,
    HardExampleRow,
    RegionOrigin,
    RegionPlan,
    RegionSource,
)
from datakeel.core.release_evidence_sign_json import DOCUMENT_LIMIT, parse_document
from datakeel.core.vision_models import MAX_SOURCE_BYTES, MAX_SOURCE_PIXELS
from datakeel.dataset_store.dataset_service import materialize_download
from datakeel.prelabel import replay_candidate_pool
from datakeel.storage.workbench_reads import revision_candidates, task_file

if TYPE_CHECKING:
    from pathlib import Path

    from datakeel.core.production_candidates import RevisionCandidates
    from datakeel.core.production_models import Project
    from datakeel.datasets.views import FileView
    from datakeel.storage.database import Database


type ImageConsumer = Callable[[Image.Image, tuple[HardExampleRow, ...]], None]


def _original(file: FileView) -> Image.Image:
    if not 0 < file.size <= MAX_SOURCE_BYTES:
        message = "region_source_size_limit"
        raise ValidationError(message)
    with materialize_download(file).path.open("rb") as stream:
        raw = stream.read(file.size + 1)
    if len(raw) != file.size or sha256(raw).hexdigest() != file.sha256:
        message = "region_source_content_changed"
        raise ValidationError(message)
    with Image.open(BytesIO(raw)) as image:
        if image.width * image.height > MAX_SOURCE_PIXELS or getattr(image, "is_animated", False):
            message = "region_requires_bounded_still_image"
            raise ValidationError(message)
        with ImageOps.exif_transpose(image) as upright:
            return visible_rgb(upright)


def _origins(source: RegionSource, saved: RevisionCandidates | None) -> tuple[RegionOrigin, ...]:
    proposals: dict[str, RegionOrigin] = {}
    if saved is not None:
        replay_candidate_pool(saved.pool, saved.pool.policy)
        proposals = {
            item.candidate_id: RegionOrigin(
                task_id=saved.task_id,
                revision_id=saved.revision_id,
                candidate_id=item.candidate_id,
                pool_digest=saved.pool.digest,
                box=item.box,
            )
            for item in saved.pool.candidates
        }
    origins: list[RegionOrigin] = []
    for region in source.regions:
        if region.box is not None:
            origins.append(RegionOrigin(task_id=source.task_id, box=region.box))
        elif region.candidate_id in proposals:
            origins.append(proposals[region.candidate_id])
        else:
            message = "unknown_region_candidate"
            raise ValidationError(message)
    return tuple(origins)


def _rows(
    source: RegionSource,
    file: FileView,
    saved: RevisionCandidates | None,
    *,
    align_edges: bool,
    consume: ImageConsumer | None,
) -> tuple[HardExampleRow, ...]:
    encoder = appearance_digest(align_edges=align_edges)
    origins = _origins(source, saved)
    with _original(file) as image:
        if saved is not None:
            tile = saved.pool.tiles[0]
            if image.size != (tile.full_width, tile.full_height):
                message = "region_source_geometry_changed"
                raise ValidationError(message)
        rows = tuple(
            HardExampleRow(
                region_id=region.region_id,
                sample_id=file.id,
                content_revision=file.sha256,
                source_group=source.source_group,
                duplicate_group=source.duplicate_group,
                split=source.split,
                encoder_digest=encoder,
                origin=origin,
                vector=encode_appearance(image, origin.box, align_edges=align_edges),
                risk_score=region.risk_score,
            )
            for region, origin in zip(source.regions, origins, strict=True)
        )
        if consume is not None:
            consume(image, rows)
        return rows


def prepare_regions(
    db: Database, plan: RegionPlan, access: AccessContext, *, consume: ImageConsumer | None = None
) -> HardExampleRequest:
    """Pin the project and version across all reads and retain no original pixels in the file."""
    plan = RegionPlan.model_validate(plan)
    encoder = appearance_digest(align_edges=plan.align_edges)
    rows: list[HardExampleRow] = []
    pinned: Project | None = None
    for source in plan.sources:
        saved = None
        if source.revision_id is None:
            project, file = task_file(db, source.task_id, access)
        else:
            saved, project, file = revision_candidates(
                db, source.task_id, source.revision_id, access
            )
        if pinned is None:
            pinned = project
        if (
            project.id != plan.project_id
            or project.version_id != pinned.version_id
            or project.dataset_id != pinned.dataset_id
        ):
            message = "region_project_version_mismatch"
            raise ValidationError(message)
        rows.extend(_rows(source, file, saved, align_edges=plan.align_edges, consume=consume))
    if pinned is None:
        message = "empty_region_plan"
        raise ValidationError(message)
    return HardExampleRequest(
        schema_version="1",
        dataset_id=pinned.dataset_id,
        version_id=pinned.version_id,
        encoder_digest=encoder,
        confirmed_seed_ids=plan.confirmed_seed_ids,
        budget=plan.budget,
        random_seed=plan.random_seed,
        diversity_weight=plan.diversity_weight,
        rows=tuple(rows),
    )


def read_regions(
    db: Database, path: Path, actor: str, *, consume: ImageConsumer | None = None
) -> HardExampleRequest:
    """Read bounded JSON and suppress raw source data and local paths in diagnostics."""
    try:
        if not path.is_file():
            raise FileNotFoundError
        with path.open("rb") as stream:
            plan = parse_document(RegionPlan, stream.read(DOCUMENT_LIMIT + 1))
        return prepare_regions(
            db, plan, AccessContext(actor=actor, entry="ask", scope="query"), consume=consume
        )
    except (OSError, ValueError, DatakeelError, Image.DecompressionBombError) as error:
        reason = str(error) if isinstance(error, ValidationError) else type(error).__name__
        Console(stderr=True).file.write(f"Could not prepare production regions. {reason}\n")
        raise SystemExit(2) from None
