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
from datakeel.core.import_errors import LocatedValidationError
from datakeel.core.training_models import (
    LeakageReport,
    SplitMember,
    SplitRequest,
    SplitSet,
    TrainingSample,
)
from datakeel.dataset_store.datasets import publish_files
from datakeel.delivery.audit_annotations import (
    import_coco_files,
    import_fiftyone_audit,
    import_hf_imagefolder_audit,
    import_yolo_files,
)
from datakeel.delivery.audit_findings import (
    audit_checks,
    audit_findings,
    audit_inventory,
    content_index,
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
    LeakageCoverage,
    ParquetAuditOptions,
)
from datakeel.delivery.audit_parquet import iter_parquet_records
from datakeel.delivery.audit_paths import audit_root, parquet_root, scan_sources
from datakeel.delivery.audit_recheck import compare_baseline, load_baseline
from datakeel.quality.scoring import score_quality
from datakeel.storage.database import Database
from datakeel.training.leakage import leakage_report

MIN_SPLITS = 2
_SPLIT_POLICY = SplitRequest(name="audit-directory", source="directory")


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
    samples: list[TrainingSample] = []
    problems: list[str] = []
    for entry in assigned:
        try:
            samples.append(training_sample(entry))
        except ValidationError as error:
            problems.append(str(error))
    if problems:
        subject = "samples could not be fingerprinted"
        raise LocatedValidationError(subject, problems)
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
        request=_SPLIT_POLICY,
        members=tuple(
            SplitMember(sample_id=entry.file.id, split=entry.split, sha256=entry.file.sha256)
            for entry in assigned
            if entry.split is not None
        ),
        distributions=(),
        created_at=datetime(1970, 1, 1, tzinfo=UTC),
    )
    return leakage_report(tuple(samples), split)


def _coverage(unassigned: int, splits: dict[str, int]) -> LeakageCoverage:
    if unassigned:
        return "incomplete_splits"
    return "checked" if len(splits) >= MIN_SPLITS else "insufficient_splits"


def _gate_failures(request: AuditRequest, result: AuditResult) -> tuple[str, ...]:
    quality, recheck = result.quality, result.recheck
    failures: list[str] = []
    if (
        quality is not None
        and request.fail_under is not None
        and quality.total < request.fail_under
    ):
        failures.append("score_below_threshold")
    if request.fail_on_leakage and result.leakage.pairs:
        failures.append("cross_split_leakage")
    if request.fail_on_leakage and result.leakage_status != "checked":
        failures.append("leakage_check_incomplete")
    if request.fail_on_new and recheck is not None:
        if not recheck.comparable:
            failures.append("recheck_not_comparable")
        elif recheck.summary.new:
            failures.append("new_findings")
    return tuple(failures)


def audit_dataset(db: Database, request: AuditRequest, workspace: Path) -> AuditResult:
    """Import into an isolated Datakeel dataset and return deterministic native engine results.

    A leakage-only request skips the image quality operator and quality scoring. A baseline
    receipt is read before any import, so an unusable baseline fails fast.
    """
    baseline = None if request.baseline is None else load_baseline(request.baseline)
    imported = _import(request, workspace)
    if not imported.entries:
        message = "No supported dataset samples found"
        raise ValidationError(message)
    ids = [entry.file.id for entry in imported.entries]
    if len(set(ids)) != len(ids):
        message = "Dataset manifests reference a sample more than once"
        raise ValidationError(message)
    entries = (
        imported.entries if request.leakage_only else inspect_entries(imported.entries, workspace)
    )
    with db.session() as session:
        publish_files(session, "Local dataset audit", tuple(entry.file for entry in entries))
        session.commit()
    quality = None if request.leakage_only else score_quality([entry.file for entry in entries])
    leakage = _leakage(entries)
    splits = dict(sorted(Counter(entry.split for entry in entries if entry.split).items()))
    unassigned = sum(entry.split is None for entry in entries)
    coverage = _coverage(unassigned, splits)
    index = content_index(entries)
    findings = audit_findings(leakage, entries, index)
    inventory = audit_inventory(entries)
    checks = audit_checks(
        leakage, _SPLIT_POLICY.image_threshold, _SPLIT_POLICY.text_threshold, coverage
    )
    recheck = None
    if baseline is not None:
        recheck = compare_baseline(baseline, findings, inventory, checks, index)
    result = AuditResult(
        format=imported.format,
        quality=quality,
        leakage=leakage,
        splits=splits,
        unassigned_count=unassigned,
        leakage_status=coverage,
        findings=findings,
        inventory=inventory,
        checks=checks,
        recheck=recheck,
    )
    return result.model_copy(update={"gate_failures": _gate_failures(request, result)})
