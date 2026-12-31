# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Zero-dependency offline reader for Hugging Face imagefolder metadata.jsonl layouts."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from pydantic import ConfigDict, Field, JsonValue

from datakeel.core.annotation_models import AnnotationBox, AnnotationRecord
from datakeel.core.errors import ValidationError
from datakeel.core.import_errors import LocatedValidationError
from datakeel.core.models import BoundaryModel
from datakeel.delivery.audit_fiftyone import (
    ImageSizeReader,
    cached_size,
    check_box_bounds,
    folder_split,
    normalize_split,
)
from datakeel.delivery.audit_import import stage_image
from datakeel.delivery.audit_models import AuditEntry, AuditImport
from datakeel.delivery.audit_paths import manifest_reference, source_text

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from datakeel.core.training_models import SplitName


class _HfFolderRow(BoundaryModel):
    """Accept Datakeel and generic Hugging Face imagefolder metadata.jsonl rows."""

    model_config = ConfigDict(extra="ignore", frozen=True)
    file_name: str = Field(min_length=1)
    annotator_id: str | None = None
    width: int | None = Field(default=None, gt=0)
    height: int | None = Field(default=None, gt=0)
    labels_json: str | None = None
    boxes_json: str | None = None
    label: str | int | None = None
    labels: tuple[str | int, ...] | None = None
    split: str | None = None
    group: str | None = None


def _coerce_label_str(value: JsonValue) -> str:
    if isinstance(value, bool):
        message = "Hugging Face imagefolder label must be a string or integer"
        raise ValidationError(message)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and value.strip():
        return value.strip()
    message = "Hugging Face imagefolder label must be a nonblank string or integer"
    raise ValidationError(message)


def _hf_labels(row: _HfFolderRow) -> tuple[str, ...] | None:
    if row.labels_json is not None:
        decoded: JsonValue = json.loads(row.labels_json)
        if decoded is None:
            return None
        if not isinstance(decoded, list):
            message = "Hugging Face imagefolder labels_json must decode to a list or null"
            raise ValidationError(message)
        return tuple(_coerce_label_str(item) for item in decoded)
    if row.labels is not None:
        return tuple(_coerce_label_str(item) for item in row.labels)
    if row.label is not None:
        return (_coerce_label_str(row.label),)
    return None


def _hf_boxes(
    row: _HfFolderRow, size_provider: Callable[[], tuple[int, int]]
) -> tuple[tuple[AnnotationBox, ...] | None, tuple[int, int] | None]:
    if row.boxes_json is None:
        return None, None
    decoded: JsonValue = json.loads(row.boxes_json)
    if decoded is None:
        return None, None
    if not isinstance(decoded, list):
        message = "Hugging Face imagefolder boxes_json must decode to a list or null"
        raise ValidationError(message)
    width, height = size_provider()
    boxes = tuple(AnnotationBox.model_validate(item) for item in decoded)
    for box in boxes:
        check_box_bounds(box, width, height, "Hugging Face imagefolder")
    return boxes, (width, height)


def _hf_split(row: _HfFolderRow, manifest: str, image_name: str) -> SplitName | None:
    if row.split is not None and row.split.strip():
        mapped = normalize_split(row.split)
        if mapped is None:
            message = f"Unsupported Hugging Face imagefolder split: {row.split}"
            raise ValidationError(message)
        return mapped
    return folder_split(manifest) or folder_split(image_name)


def _hf_row_entry(
    root: Path,
    manifest: str,
    row: _HfFolderRow,
    workspace: Path,
    image_size: ImageSizeReader,
) -> AuditEntry:
    name = manifest_reference(root, manifest, row.file_name)
    entry = stage_image(root, name, workspace)
    size_provider = cached_size(entry.file, image_size)
    dimensions: tuple[int, int] | None = None
    if row.width is not None and row.height is not None:
        dimensions = size_provider()
        if (row.width, row.height) != dimensions:
            message = "Hugging Face imagefolder dimensions do not match the source image"
            raise ValidationError(message)
    labels = _hf_labels(row)
    boxes, box_dims = _hf_boxes(row, size_provider)
    dims = dimensions or box_dims
    annotator = (
        row.annotator_id.strip() if row.annotator_id and row.annotator_id.strip() else "audit"
    )
    annotations: tuple[AnnotationRecord, ...] = ()
    if labels is not None or boxes is not None:
        annotations = (
            AnnotationRecord(
                sample_id=name,
                annotator_id=annotator,
                labels=labels,
                boxes=boxes,
                image_width=dims[0] if dims is not None else None,
                image_height=dims[1] if dims is not None else None,
            ),
        )
    group = row.group.strip() if row.group and row.group.strip() else None
    return entry.model_copy(
        update={
            "split": _hf_split(row, manifest, name),
            "annotations": annotations,
            "group": group,
        }
    )


def import_hf_imagefolder_files(
    root: Path,
    manifests: tuple[str, ...],
    workspace: Path,
    image_size: ImageSizeReader,
) -> AuditImport:
    """Import Hugging Face imagefolder metadata.jsonl splits without datasets or pyarrow."""
    if not manifests:
        message = "Hugging Face imagefolder audit requires metadata.jsonl"
        raise ValidationError(message)
    entries: list[AuditEntry] = []
    problems: list[str] = []
    for manifest in manifests:
        for number, line in enumerate(source_text(root, manifest).splitlines(), 1):
            if not line.strip():
                continue
            row = _HfFolderRow.model_validate_json(line)
            try:
                entries.append(_hf_row_entry(root, manifest, row, workspace, image_size))
            except ValidationError as error:
                problems.append(f"{manifest} line {number} ({row.file_name}): {error}")
    if problems:
        subject = "invalid Hugging Face imagefolder rows"
        raise LocatedValidationError(subject, problems)
    return AuditImport(format="hf-imagefolder", entries=tuple(entries))
