# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Adapt on-disk COCO and YOLO layouts to the existing detection import validators."""

import json
from pathlib import Path

import yaml

from datakeel.core.errors import ValidationError
from datakeel.core.evidence_inputs import IMAGE_SUFFIXES
from datakeel.core.import_errors import LocatedValidationError
from datakeel.core.models import FileItem, JsonDocument
from datakeel.core.training_export_models import CocoDataset, YoloDataset, YoloImage
from datakeel.core.training_models import SplitName
from datakeel.delivery.audit_fiftyone import import_fiftyone_files
from datakeel.delivery.audit_hf import import_hf_imagefolder_files
from datakeel.delivery.audit_import import stage_image
from datakeel.delivery.audit_models import AuditEntry, AuditImport
from datakeel.delivery.audit_paths import manifest_reference, relative_name, source_text
from datakeel.operators.image.helpers import open_image
from datakeel.training.importers import import_coco, import_yolo


def _prefixed(manifest: str, error: LocatedValidationError) -> list[str]:
    return [f"{manifest}: {problem}" for problem in error.problems]


def import_coco_files(root: Path, manifests: tuple[str, ...], workspace: Path) -> AuditImport:
    """Validate COCO boxes/categories and verify declared geometry against decoded images.

    Every invalid annotation and size mismatch across all manifests is reported at once.
    """
    entries: list[AuditEntry] = []
    problems: list[str] = []
    for manifest in manifests:
        document = CocoDataset.model_validate_json(source_text(root, manifest))
        try:
            records = import_coco(document, "audit")
        except LocatedValidationError as error:
            problems.extend(_prefixed(manifest, error))
            continue
        for image, record in zip(document.images, records, strict=True):
            name = manifest_reference(root, manifest, image.file_name)
            entry = stage_image(root, name, workspace)
            with open_image(entry.file) as decoded:
                if decoded.size != (image.width, image.height):
                    problems.append(
                        f"{manifest}: image {image.id} ({name}) declares "
                        f"{image.width}x{image.height} but decodes as "
                        f"{decoded.size[0]}x{decoded.size[1]}; COCO dimensions do not match "
                        "the source image"
                    )
                    continue
            entries.append(
                entry.model_copy(
                    update={
                        "annotations": (record.model_copy(update={"sample_id": name}),),
                    }
                )
            )
    if problems:
        subject = "invalid COCO annotations"
        raise LocatedValidationError(subject, problems)
    return AuditImport(format="coco", entries=tuple(entries))


def _names(document: JsonDocument) -> tuple[str, ...]:
    names = document.root.get("names")
    if isinstance(names, dict):
        try:
            names = [names[str(index)] for index in range(len(names))]
        except KeyError as error:
            message = "YOLO names must use contiguous zero-based class IDs"
            raise ValidationError(message) from error
    if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        message = "YOLO requires a names list or zero-based names mapping"
        raise ValidationError(message)
    return tuple(name for name in names if isinstance(name, str))


def _label_path(image: str) -> str:
    parts = list(Path(image).with_suffix(".txt").parts)
    if "images" in parts:
        parts[parts.index("images")] = "labels"
    return Path(*parts).as_posix()


def _yolo_entry(
    root: Path,
    name: str,
    workspace: Path,
    names: tuple[str, ...],
    context: tuple[tuple[str, ...], list[str]],
) -> AuditEntry:
    files, problems = context
    entry = stage_image(root, name, workspace)
    label = _label_path(name)
    if label not in files:
        return entry
    with open_image(entry.file) as image:
        document = YoloDataset(
            names=names,
            images=(
                YoloImage(
                    sample_id=name,
                    width=image.width,
                    height=image.height,
                    labels=source_text(root, label),
                ),
            ),
        )
    try:
        annotations = import_yolo(document, "audit")
    except LocatedValidationError as error:
        prefix = f"labels for {name}, "
        problems.extend(f"{label}, {item.removeprefix(prefix)}" for item in error.problems)
        return entry
    return entry.model_copy(update={"annotations": annotations})


def import_yolo_files(
    root: Path, manifests: tuple[str, ...], files: tuple[str, ...], workspace: Path
) -> AuditImport:
    """Read standard dataset YAML and images/labels split folders without external paths.

    Every invalid label row across all splits is reported with its label file and line number.
    """
    entries: list[AuditEntry] = []
    problems: list[str] = []
    for manifest in manifests:
        raw: object = yaml.safe_load(source_text(root, manifest))
        # YAML allows integer class keys; JSON vocabulary normalizes them before validation.
        document = JsonDocument.model_validate_json(json.dumps(raw))
        names = _names(document)
        base = document.root.get("path", ".")
        if not isinstance(base, str):
            message = "YOLO path must be relative text"
            raise ValidationError(message)
        base = relative_name(str(Path(manifest).parent), base)
        for split in ("train", "val", "test"):
            value = document.root.get(split)
            if value is None:
                continue
            entries.extend(
                _yolo_split(
                    root,
                    (base, value),
                    split,
                    names,
                    context=(files, problems),
                    workspace=workspace,
                )
            )
    if problems:
        subject = "invalid YOLO label rows"
        raise LocatedValidationError(subject, problems)
    return AuditImport(format="yolo", entries=tuple(entries))


def _yolo_split(
    root: Path,
    location_spec: tuple[str, object],
    split: SplitName,
    names: tuple[str, ...],
    *,
    context: tuple[tuple[str, ...], list[str]],
    workspace: Path,
) -> tuple[AuditEntry, ...]:
    base, value = location_spec
    files = context[0]
    if not isinstance(value, str):
        message = "YOLO split must name one relative image directory or image-list file"
        raise ValidationError(message)
    location = relative_name(base, value)
    selected = tuple(
        name
        for name in files
        if name.startswith(location.rstrip("/") + "/")
        and Path(name).suffix.lower() in IMAGE_SUFFIXES
    )
    if Path(location).suffix == ".txt":
        selected = tuple(
            relative_name(base, line.strip())
            for line in source_text(root, location).splitlines()
            if line.strip()
        )
    if not selected:
        message = f"YOLO {split} has no images"
        raise ValidationError(message)
    return tuple(
        _yolo_entry(root, name, workspace, names, context).model_copy(update={"split": split})
        for name in selected
    )


def _decoded_size(file: FileItem) -> tuple[int, int]:
    with open_image(file) as decoded:
        return decoded.size


def import_fiftyone_audit(root: Path, manifests: tuple[str, ...], workspace: Path) -> AuditImport:
    """Delegate FiftyOne imports while supplying image geometry through the permitted opener."""
    return import_fiftyone_files(root, manifests, workspace, _decoded_size)


def import_hf_imagefolder_audit(
    root: Path, manifests: tuple[str, ...], workspace: Path
) -> AuditImport:
    """Delegate HF imagefolder imports using the permitted image opener."""
    return import_hf_imagefolder_files(root, manifests, workspace, _decoded_size)
