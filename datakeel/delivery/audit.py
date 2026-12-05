# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Compose safe BYOD imports, native quality inspection and measured cross-split leakage."""

import hashlib
import json
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from datakeel.core.errors import ValidationError
from datakeel.core.evidence_inputs import IMAGE_SUFFIXES
from datakeel.core.training_models import LeakageReport, SplitMember, SplitRequest, SplitSet
from datakeel.dataset_store.datasets import publish_files
from datakeel.delivery.audit_annotations import (
    import_coco_files,
    import_fiftyone_audit,
    import_hf_imagefolder_audit,
    import_yolo_files,
)
from datakeel.delivery.audit_import import (
    detect_format,
    import_records,
    manifest_names,
    stage_image,
    stage_records,
)
from datakeel.delivery.audit_inspection import inspect_entries, training_sample
from datakeel.delivery.audit_models import (
    AuditEntry,
    AuditFormat,
    AuditImport,
    AuditRequest,
    AuditResult,
    ParquetAuditOptions,
)
from datakeel.delivery.audit_parquet import iter_parquet_records
from datakeel.delivery.audit_paths import audit_root, parquet_root, scan_sources
from datakeel.quality.scoring import score_quality
from datakeel.storage.database import Database
from datakeel.training.leakage import leakage_report

MIN_SPLITS = 2


def _import_detected(
    root: Path,
    files: tuple[str, ...],
    selected: str | None,
    format_name: AuditFormat,
    workspace: Path,
) -> AuditImport:
    if format_name == "images":
        if selected:
            message = "Images format requires a directory"
            raise ValidationError(message)
        return AuditImport(
            format="images",
            entries=tuple(
                stage_image(root, name, workspace)
                for name in files
                if Path(name).suffix.lower() in IMAGE_SUFFIXES
            ),
        )
    if format_name == "fiftyone":
        manifests = (
            (selected,)
            if selected is not None
            else tuple(name for name in files if Path(name).name == "samples.json")
        )
        return import_fiftyone_audit(root, manifests, workspace)
    if format_name == "hf-imagefolder":
        manifests = (
            (selected,)
            if selected is not None
            else tuple(name for name in files if Path(name).name == "metadata.jsonl")
        )
        return import_hf_imagefolder_audit(root, manifests, workspace)
    suffixes = {"coco": {".json"}, "yolo": {".yaml", ".yml"}, "jsonl": {".jsonl"}, "csv": {".csv"}}
    manifests = manifest_names(files, selected, suffixes[format_name])
    if format_name == "coco":
        return import_coco_files(root, manifests, workspace)
    if format_name == "yolo":
        return import_yolo_files(root, manifests, files, workspace)
    return import_records(root, manifests, workspace, format_name)


def _import(request: AuditRequest, workspace: Path) -> AuditImport:
    if request.format == "parquet":
        root, selected = parquet_root(request.path)
        files = (selected,) if selected else scan_sources(root, suffix=".parquet")
        if not files or (selected and Path(selected).suffix.lower() != ".parquet"):
            message = "Parquet audit requires a .parquet file or a directory of .parquet shards"
            raise ValidationError(message)
        options = request.parquet or ParquetAuditOptions()
        with closing(iter_parquet_records(root, files, options)) as rows:
            return stage_records(root, rows, workspace, "parquet")
    root, selected = audit_root(request.path)
    files = (
        scan_sources(root)
        if selected is None or Path(selected).suffix.lower() in {".yaml", ".yml"}
        else (selected,)
    )
    format_name = (
        detect_format(root, files, selected) if request.format == "auto" else request.format
    )
    return _import_detected(root, files, selected, format_name, workspace)


def _leakage(entries: tuple[AuditEntry, ...]) -> LeakageReport:
    assigned = tuple(entry for entry in entries if entry.split is not None)
    samples = tuple(training_sample(entry) for entry in assigned)
    identity = hashlib.sha256(
        json.dumps(
            [entry.model_dump(mode="json", exclude={"file": {"path"}}) for entry in entries],
            sort_keys=True,
            ensure_ascii=False,
        ).encode()
    ).hexdigest()
    split = SplitSet(
        id="audit-splits",
        dataset_id="audit",
        version_id=identity,
        request=SplitRequest(name="audit-directory", source="directory"),
        members=tuple(
            SplitMember(sample_id=entry.file.id, split=entry.split, sha256=entry.file.sha256)
            for entry in assigned
            if entry.split is not None
        ),
        distributions=(),
        created_at=datetime(1970, 1, 1, tzinfo=UTC),
    )
    return leakage_report(samples, split)


def audit_dataset(db: Database, request: AuditRequest, workspace: Path) -> AuditResult:
    """Import into an isolated Datakeel dataset and return deterministic native engine results."""
    imported = _import(request, workspace)
    if not imported.entries:
        message = "No supported dataset samples found"
        raise ValidationError(message)
    ids = [entry.file.id for entry in imported.entries]
    if len(set(ids)) != len(ids):
        message = "Dataset manifests reference a sample more than once"
        raise ValidationError(message)
    entries = inspect_entries(imported.entries, workspace)
    with db.session() as session:
        publish_files(session, "Local dataset audit", tuple(entry.file for entry in entries))
        session.commit()
    quality = score_quality([entry.file for entry in entries])
    leakage = _leakage(entries)
    splits = dict(sorted(Counter(entry.split for entry in entries if entry.split).items()))
    unassigned = sum(entry.split is None for entry in entries)
    failures: list[str] = []
    if request.fail_under is not None and quality.total < request.fail_under:
        failures.append("score_below_threshold")
    if request.fail_on_leakage and leakage.pairs:
        failures.append("cross_split_leakage")
    if request.fail_on_leakage and (unassigned or len(splits) < MIN_SPLITS):
        failures.append("leakage_check_incomplete")
    return AuditResult(
        format=imported.format,
        quality=quality,
        leakage=leakage,
        splits=splits,
        unassigned_count=unassigned,
        leakage_status="incomplete_splits"
        if unassigned
        else "checked"
        if len(splits) >= MIN_SPLITS
        else "insufficient_splits",
        gate_failures=tuple(failures),
    )
