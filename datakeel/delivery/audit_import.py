# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Detect local formats and stage image folders or explicit JSONL/CSV record manifests."""

import csv
import hashlib
import io
import json
from pathlib import Path

from datakeel.core.annotation_models import AnnotationRecord
from datakeel.core.errors import ValidationError
from datakeel.core.models import FileItem
from datakeel.core.training_models import SplitName
from datakeel.delivery.audit_models import AuditEntry, AuditFormat, AuditImport, AuditRecord
from datakeel.delivery.audit_paths import relative_name, source_text, stage_source


def directory_split(name: str) -> SplitName | None:
    """Read only source-relative split folders, never names in the host's absolute path."""
    for part in Path(name).parts[:-1]:
        if part in {"train", "val", "test"}:
            return "train" if part == "train" else "val" if part == "val" else "test"
    return None


def stage_image(root: Path, name: str, workspace: Path) -> AuditEntry:
    """Stage an image with stable relative identity and measured byte content hash."""
    destination = workspace / (hashlib.sha256(name.encode()).hexdigest() + Path(name).suffix)
    stage_source(root, name, destination)
    with destination.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    return AuditEntry(
        file=FileItem(
            id=name,
            path=str(destination),
            filename=name,
            size=destination.stat().st_size,
            sha256=checksum,
            modality="image",
        ),
        split=directory_split(name),
    )


def detect_format(root: Path, names: tuple[str, ...], selected: str | None) -> AuditFormat:
    """Prefer declared manifests and reject ambiguous mixtures instead of dropping samples."""
    candidates: set[AuditFormat] = set()
    for name in (selected,) if selected else names:
        suffix = Path(name).suffix.lower()
        if suffix in {".yaml", ".yml"}:
            candidates.add("yolo")
        elif suffix in {".jsonl", ".csv"}:
            candidates.add("jsonl" if suffix == ".jsonl" else "csv")
        elif suffix == ".json":
            document: object = json.loads(source_text(root, name))
            if (
                isinstance(document, dict)
                and {"images", "annotations", "categories"} <= document.keys()
            ):
                candidates.add("coco")
    if len(candidates) > 1:
        message = "Ambiguous dataset manifests; select --format explicitly"
        raise ValidationError(message)
    if candidates:
        return candidates.pop()
    if selected:
        message = "Unrecognized manifest; choose a supported format"
        raise ValidationError(message)
    return "images"


def manifest_names(
    names: tuple[str, ...], selected: str | None, suffixes: set[str]
) -> tuple[str, ...]:
    """Select all matching split manifests, or exactly the user-supplied manifest."""
    return tuple(
        name
        for name in ((selected,) if selected else names)
        if Path(name).suffix.lower() in suffixes
    )


def _record_entry(
    record: AuditRecord, identity: str, root: Path, manifest: str, workspace: Path
) -> AuditEntry:
    if (record.path is None) == (record.text is None):
        message = "Each record requires exactly one of path or text"
        raise ValidationError(message)
    if record.path is not None:
        name = relative_name(str(Path(manifest).parent), record.path)
        entry = stage_image(root, name, workspace)
    else:
        text = (record.text or "").encode("utf-8")
        destination = workspace / (hashlib.sha256(identity.encode()).hexdigest() + ".txt")
        destination.write_bytes(text)
        entry = AuditEntry(
            file=FileItem(
                id=identity,
                path=str(destination),
                filename=identity,
                modality="text",
                sha256=hashlib.sha256(text).hexdigest(),
                size=len(text),
                metadata={"empty": not text.strip()},
            )
        )
    annotations = (
        (
            AnnotationRecord(
                sample_id=entry.file.id,
                annotator_id="audit",
                labels=(record.label,),
            ),
        )
        if record.label is not None
        else ()
    )
    return entry.model_copy(
        update={
            "split": record.split or directory_split(manifest) or entry.split,
            "annotations": annotations,
            "group": record.group,
        }
    )


def import_records(
    root: Path, manifests: tuple[str, ...], workspace: Path, format_name: AuditFormat
) -> AuditImport:
    """Import one text record or referenced image per JSONL/CSV row, preserving declared splits."""
    entries: list[AuditEntry] = []
    for manifest in manifests:
        text = source_text(root, manifest)
        rows = (
            (
                AuditRecord.model_validate(
                    {key: value for key, value in row.items() if value != ""}
                )
                for row in csv.DictReader(io.StringIO(text))
            )
            if format_name == "csv"
            else (
                AuditRecord.model_validate_json(line) for line in text.splitlines() if line.strip()
            )
        )
        entries.extend(
            _record_entry(record, f"{manifest}#{index}", root, manifest, workspace)
            for index, record in enumerate(rows, 1)
        )
    return AuditImport(format=format_name, entries=tuple(entries))
