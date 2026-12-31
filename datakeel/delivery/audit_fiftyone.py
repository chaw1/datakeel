# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Zero-dependency offline reader for FiftyOneDataset exports (samples.json + relative media)."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import ConfigDict, JsonValue

from datakeel.core.annotation_models import AnnotationBox, AnnotationRecord
from datakeel.core.errors import ValidationError
from datakeel.core.import_errors import LocatedValidationError
from datakeel.core.models import BoundaryModel, FileItem
from datakeel.delivery.audit_import import stage_image
from datakeel.delivery.audit_models import AuditEntry, AuditImport
from datakeel.delivery.audit_paths import manifest_reference, source_text

if TYPE_CHECKING:
    from datakeel.core.training_models import SplitName

ImageSizeReader = Callable[[FileItem], tuple[int, int]]
SPLIT_ALIASES: dict[str, SplitName] = {
    "train": "train",
    "val": "val",
    "validation": "val",
    "test": "test",
}
UNIT_EPSILON = 1e-6
_BBOX_COORDINATE_COUNT = 4


class _FiftyOneExportDocument(BoundaryModel):
    """Accept standard FiftyOne samples.json while ignoring upstream metadata extensions."""

    model_config = ConfigDict(extra="ignore", frozen=True)
    samples: tuple[dict[str, JsonValue], ...]


def normalize_split(value: str) -> SplitName | None:
    """Normalize train/val/validation/test split labels to Datakeel SplitName."""
    return SPLIT_ALIASES.get(value.strip().lower())


def folder_split(name: str) -> SplitName | None:
    """Resolve train/val/validation/test from source-relative parent directories."""
    for part in Path(name).parts[:-1]:
        mapped = normalize_split(part)
        if mapped is not None:
            return mapped
    return None


def check_box_bounds(box: AnnotationBox, width: int, height: int, label: str) -> None:
    """Verify pixel xyxy bounds fall inside the decoded image frame."""
    valid_origin = box.x1 >= -UNIT_EPSILON and box.y1 >= -UNIT_EPSILON
    valid_extent = box.x2 > box.x1 and box.y2 > box.y1
    inside_frame = box.x2 <= width + UNIT_EPSILON and box.y2 <= height + UNIT_EPSILON
    if not (valid_origin and valid_extent and inside_frame):
        message = f"{label} bounding box falls outside the decoded image bounds"
        raise ValidationError(message)


def cached_size(file: FileItem, image_size: ImageSizeReader) -> Callable[[], tuple[int, int]]:
    """Decode image dimensions at most once per sample, only when geometry is required."""
    cached: tuple[int, int] | None = None

    def read() -> tuple[int, int]:
        nonlocal cached
        if cached is None:
            cached = image_size(file)
        return cached

    return read


def _fiftyone_split(sample: dict[str, JsonValue], fallback_path: str) -> SplitName | None:
    found: set[SplitName] = set()
    tags = sample.get("tags")
    if tags is not None:
        if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
            message = "FiftyOne sample tags must be a list of strings"
            raise ValidationError(message)
        for tag in tags:
            if isinstance(tag, str):
                mapped = normalize_split(tag)
                if mapped is not None:
                    found.add(mapped)
    explicit = sample.get("split")
    if isinstance(explicit, str) and explicit.strip():
        mapped = normalize_split(explicit)
        if mapped is None:
            message = f"Unsupported FiftyOne split name: {explicit}"
            raise ValidationError(message)
        found.add(mapped)
    if len(found) > 1:
        message = "FiftyOne sample declares conflicting split tags"
        raise ValidationError(message)
    if found:
        return next(iter(found))
    return folder_split(fallback_path)


def _fiftyone_group(sample: dict[str, JsonValue]) -> str | None:
    raw = sample.get("group")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    if isinstance(raw, dict):
        for key in ("id", "name"):
            value = raw.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def _fiftyone_label_field(sample: dict[str, JsonValue]) -> dict[str, JsonValue] | None:
    if "ground_truth" in sample:
        value = sample["ground_truth"]
        return value if isinstance(value, dict) else None
    for key in ("detections", "classifications", "label"):
        value = sample.get(key)
        if isinstance(value, dict) and isinstance(value.get("_cls"), str):
            return value
    return None


def _fiftyone_box(raw: JsonValue, width: int, height: int) -> AnnotationBox:
    if not isinstance(raw, dict):
        message = "FiftyOne detection items must be JSON objects"
        raise ValidationError(message)
    category = raw.get("label")
    coords = raw.get("bounding_box")
    if not isinstance(category, str) or not category.strip():
        message = "FiftyOne detection requires a nonblank label"
        raise ValidationError(message)
    if not isinstance(coords, list) or len(coords) != _BBOX_COORDINATE_COUNT:
        message = "FiftyOne bounding_box must contain four numeric values [x, y, w, h]"
        raise ValidationError(message)
    numbers: list[float] = []
    for item in coords:
        if not isinstance(item, (int, float)) or isinstance(item, bool):
            message = "FiftyOne bounding_box must contain four numeric values [x, y, w, h]"
            raise ValidationError(message)
        numbers.append(float(item))
    x, y, box_w, box_h = numbers
    finite_positive = (
        all(math.isfinite(v) for v in (x, y, box_w, box_h)) and box_w > 0 and box_h > 0
    )
    in_unit = (
        x >= -UNIT_EPSILON
        and y >= -UNIT_EPSILON
        and x + box_w <= 1.0 + UNIT_EPSILON
        and y + box_h <= 1.0 + UNIT_EPSILON
    )
    if not (finite_positive and in_unit):
        message = "FiftyOne bounding_box coordinates must stay within normalized [0, 1] bounds"
        raise ValidationError(message)
    box = AnnotationBox(
        category=category.strip(),
        x1=max(0.0, x) * width,
        y1=max(0.0, y) * height,
        x2=min(1.0, x + box_w) * width,
        y2=min(1.0, y + box_h) * height,
    )
    check_box_bounds(box, width, height, "FiftyOne")
    return box


def _extract_classification_label(item: JsonValue) -> str:
    if not isinstance(item, dict):
        message = "FiftyOne classification entries must be JSON objects"
        raise ValidationError(message)
    label = item.get("label")
    if not isinstance(label, str) or not label.strip():
        message = "FiftyOne classification entry requires a nonblank label"
        raise ValidationError(message)
    return label.strip()


def _fiftyone_annotations(
    sample: dict[str, JsonValue],
    sample_id: str,
    size_provider: Callable[[], tuple[int, int]],
) -> tuple[AnnotationRecord, ...]:
    field = _fiftyone_label_field(sample)
    if field is None:
        return ()
    kind = field.get("_cls")
    if kind == "Classification":
        label = field.get("label")
        if not isinstance(label, str) or not label.strip():
            message = "FiftyOne Classification requires a nonblank label"
            raise ValidationError(message)
        return (
            AnnotationRecord(sample_id=sample_id, annotator_id="audit", labels=(label.strip(),)),
        )
    if kind == "Classifications":
        items = field.get("classifications")
        if not isinstance(items, list):
            message = "FiftyOne Classifications requires a classifications list"
            raise ValidationError(message)
        labels = tuple(_extract_classification_label(item) for item in items)
        return (AnnotationRecord(sample_id=sample_id, annotator_id="audit", labels=labels),)
    if kind == "Detections":
        items = field.get("detections")
        if not isinstance(items, list):
            message = "FiftyOne Detections requires a detections list"
            raise ValidationError(message)
        width, height = size_provider()
        boxes = tuple(_fiftyone_box(item, width, height) for item in items)
        return (
            AnnotationRecord(
                sample_id=sample_id,
                annotator_id="audit",
                boxes=boxes,
                image_width=width,
                image_height=height,
            ),
        )
    return ()


def _check_fiftyone_metadata(root: Path, manifest: str) -> None:
    parent = Path(manifest).parent
    meta_name = (parent / "metadata.json").as_posix() if str(parent) != "." else "metadata.json"
    try:
        raw_text = source_text(root, meta_name)
    except FileNotFoundError:
        return
    document: JsonValue = json.loads(raw_text)
    if not isinstance(document, dict):
        message = "FiftyOne metadata.json must be a JSON object"
        raise ValidationError(message)
    media_type = document.get("media_type")
    if media_type is not None and media_type != "image":
        message = f"FiftyOne audit supports image datasets only; found media_type={media_type!r}"
        raise ValidationError(message)


def _check_declared_size(
    sample: dict[str, JsonValue], size_provider: Callable[[], tuple[int, int]]
) -> None:
    meta = sample.get("metadata")
    if not isinstance(meta, dict):
        return
    declared_w = meta.get("width")
    declared_h = meta.get("height")
    has_ints = (
        isinstance(declared_w, int)
        and not isinstance(declared_w, bool)
        and isinstance(declared_h, int)
        and not isinstance(declared_h, bool)
    )
    if has_ints and (declared_w, declared_h) != size_provider():
        message = "FiftyOne dimensions do not match the source image"
        raise ValidationError(message)


def import_fiftyone_files(
    root: Path,
    manifests: tuple[str, ...],
    workspace: Path,
    image_size: ImageSizeReader,
) -> AuditImport:
    """Import offline FiftyOneDataset exports (samples.json + relative media) without fiftyone."""
    if not manifests:
        message = "FiftyOne audit requires samples.json"
        raise ValidationError(message)
    entries: list[AuditEntry] = []
    problems: list[str] = []
    for manifest in manifests:
        _check_fiftyone_metadata(root, manifest)
        document = _FiftyOneExportDocument.model_validate_json(source_text(root, manifest))
        for sample in document.samples:
            filepath = sample.get("filepath")
            if not isinstance(filepath, str) or not filepath.strip():
                message = "FiftyOne sample requires a relative filepath string"
                raise ValidationError(message)
            name = manifest_reference(root, manifest, filepath)
            entry = stage_image(root, name, workspace)
            size_provider = cached_size(entry.file, image_size)
            try:
                _check_declared_size(sample, size_provider)
                annotations = _fiftyone_annotations(sample, name, size_provider)
                split = _fiftyone_split(sample, name)
            except ValidationError as error:
                problems.append(f"{manifest}: {name}: {error}")
                continue
            entries.append(
                entry.model_copy(
                    update={
                        "split": split,
                        "annotations": annotations,
                        "group": _fiftyone_group(sample),
                    }
                )
            )
    if problems:
        subject = "invalid FiftyOne samples"
        raise LocatedValidationError(subject, problems)
    return AuditImport(format="fiftyone", entries=tuple(entries))
