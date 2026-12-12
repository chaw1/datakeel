# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Label one task image with a cloud model: views, requests, parsing, confidence and cost."""

from decimal import Decimal
from typing import NamedTuple

import httpx
from PIL import Image

from datakeel.annotation_qa import agreements, object_confidence
from datakeel.core.annotation_models import AnnotationBox, AnnotationRecord
from datakeel.core.models import new_id
from datakeel.core.prelabel_models import PrelabelCall, PrelabelDrop
from datakeel.core.production_candidates import RevisionCandidates
from datakeel.core.production_catalog_models import ParsedPrediction
from datakeel.prelabel import (
    CloudRequest,
    ParsedReply,
    call_views,
    cloud_request,
    prepare_cloud_views,
)
from datakeel.storage.evidence_artifacts import (
    ARTIFACT_ERRORS,
    CandidateArtifact,
    publish_candidates,
)
from datakeel.storage.production_task_images import sample_image

__all__ = ["FAILURE_MESSAGES", "CloudRequest", "ImageOutcome", "cloud_request", "label_image"]

FAILURE_MESSAGES = {
    "timeout": "The provider did not answer before the configured timeout",
    "rate_limited": "The provider rejected the request as rate limited (HTTP 429)",
    "network_error": "The provider could not be reached",
    "invalid_response": "The provider reply was not the requested JSON",
    "image_unreadable": "The task image could not be decoded",
    "candidate_storage_failed": "The candidate snapshot could not be stored",
}


class ImageOutcome(NamedTuple):
    """One image's calls and drops, plus either a draft or a failure code."""

    calls: tuple[PrelabelCall, ...]
    drops: tuple[PrelabelDrop, ...]
    prediction: ParsedPrediction | None
    failure: str | None
    evidence: CandidateArtifact | None = None

    @property
    def cost(self) -> Decimal:
        """Sum the measured cost of every call made for this image."""
        return sum((Decimal(str(call.cost)) for call in self.calls), Decimal(0))


def _draft(
    request: CloudRequest,
    sample_id: str,
    size: tuple[int, int],
    primary: ParsedReply,
    mirrored: ParsedReply | None,
) -> ParsedPrediction:
    source = request.config.confidence_source if request.config.cross_check else "self"
    confidences: list[float] = []
    labels: tuple[str, ...] | None = None
    if "classification" in request.kinds:
        labels = (primary.labels or ())[: 1 if request.single_label else None]
        if labels:
            agree = None if mirrored is None else float(set(mirrored.labels or ()) == set(labels))
            confidences.append(object_confidence(primary.labels_confidence, agree, source))
    boxes: tuple[AnnotationBox, ...] | None = None
    if "box" in request.kinds:
        found = [(item.label, item.box) for item in primary.objects]
        checks = (
            agreements(found, [(item.label, item.box) for item in mirrored.objects])
            if mirrored
            else None
        )
        boxes = tuple(
            AnnotationBox(
                category=item.label, x1=item.box[0], y1=item.box[1], x2=item.box[2], y2=item.box[3]
            )
            for item in primary.objects
        )
        confidences.extend(
            object_confidence(item.confidence, checks[index] if checks else None, source)
            for index, item in enumerate(primary.objects)
        )
    return ParsedPrediction(
        filename=sample_id,
        annotation=AnnotationRecord(
            sample_id=sample_id,
            annotator_id=request.model.name,
            labels=labels,
            boxes=boxes,
            image_width=size[0],
            image_height=size[1],
        ),
        confidence=round(sum(confidences) / len(confidences), 6) if confidences else 0.0,
        object_confidences=tuple(confidences),
    )


def label_image(
    request: CloudRequest,
    sample_id: str,
    key: str | None,
    client: httpx.Client,
    *,
    task_id: str | None = None,
) -> ImageOutcome:
    """Send every view in parallel; a failed or unparseable primary view fails the image."""
    if key is None:
        return ImageOutcome((), (), None, "image_unreadable")
    try:
        with sample_image(key) as image:
            views, tiles = prepare_cloud_views(image, request.config)
            size = (image.width, image.height)
    except (OSError, ValueError, Image.DecompressionBombError):
        return ImageOutcome((), (), None, "image_unreadable")

    batch = call_views(request, sample_id, views, tiles, client)
    if batch.primary is None:
        return ImageOutcome(batch.calls, (), None, batch.failure)
    draft = _draft(request, sample_id, size, batch.primary, batch.mirrored)
    artifact = None
    if batch.evidence is not None and task_id is not None:
        snapshot = RevisionCandidates(
            task_id=task_id,
            revision_id=new_id(),
            sample_id=sample_id,
            model_name=request.model.name,
            model_version=request.model.version,
            pool=batch.evidence,
        )
        try:
            artifact = publish_candidates(snapshot)
        except ARTIFACT_ERRORS:
            return ImageOutcome(batch.calls, batch.drops, None, "candidate_storage_failed")
    return ImageOutcome(batch.calls, batch.drops, draft, None, artifact)
