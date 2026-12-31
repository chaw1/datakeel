# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Run native image inspection and training fingerprints on private staged samples."""

from pathlib import Path

import numpy as np
from PIL import Image

from datakeel.core.errors import ValidationError
from datakeel.core.models import FileItem
from datakeel.core.training_models import TrainingSample
from datakeel.delivery.audit_models import AuditEntry
from datakeel.operators.base import ImageQualityParams
from datakeel.operators.evidence.image_phash import dhash
from datakeel.operators.image.helpers import open_image
from datakeel.operators.image.quality import execute
from datakeel.training.text_hashes import short_template_hashes, simhash

UNIFORM_STD_THRESHOLD = 3


def inspect_entries(entries: tuple[AuditEntry, ...], workspace: Path) -> tuple[AuditEntry, ...]:
    """Retain corrupt images as measured failures and feed real quality observations to scoring."""
    inspected = execute(
        [entry.file for entry in entries if entry.file.modality == "image"],
        workspace,
        ImageQualityParams(),
    )
    images = {file.id: file for file in inspected.files}
    output: list[AuditEntry] = []
    for entry in entries:
        file = images.get(entry.file.id, entry.file)
        if entry.annotations:
            file = file.model_copy(
                update={
                    "metadata": {
                        **file.metadata,
                        "annotations": [
                            record.model_dump(mode="json") for record in entry.annotations
                        ],
                    }
                }
            )
        output.append(entry.model_copy(update={"file": file}))
    return tuple(output)


def _image_sample(file: FileItem) -> TrainingSample:
    if file.metadata.get("image_error"):
        return TrainingSample(file=file)
    try:
        with open_image(file) as image:
            fingerprint = int(dhash(image), 16)
            pixels = np.asarray(image.convert("RGB").resize((32, 32)), dtype=np.float64)
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        # Only reachable without the quality operator, which records decode failures itself.
        message = f"{file.id}: image could not be decoded ({type(error).__name__})"
        raise ValidationError(message) from error
    mean = np.mean(pixels, axis=(0, 1))
    color = (round(float(mean[0])), round(float(mean[1])), round(float(mean[2])))
    return TrainingSample(
        file=file,
        image_hash=fingerprint,
        image_uniform=float(np.max(np.std(pixels, axis=(0, 1)))) < UNIFORM_STD_THRESHOLD,
        image_color=color,
    )


def training_sample(entry: AuditEntry) -> TrainingSample:
    """Use native dHash/SimHash plus low-texture and short-template confirmation evidence."""
    if entry.file.modality == "image":
        sample = _image_sample(entry.file)
    else:
        text = Path(entry.file.path).read_text(encoding="utf-8")
        content, template = short_template_hashes(text)
        sample = TrainingSample(
            file=entry.file,
            text_hash=simhash(text),
            text_content_hash=content,
            text_template_hash=template,
        )
    return sample.model_copy(update={"annotations": entry.annotations, "group": entry.group})
