# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Frozen local audit inputs and deterministic, portable result contracts."""

from pathlib import Path
from typing import Literal

from pydantic import Field

from datakeel.core.annotation_models import AnnotationRecord
from datakeel.core.models import BoundaryModel, FileItem
from datakeel.core.training_models import LeakageReport, SplitName
from datakeel.quality.models import QualityView

AuditFormat = Literal["auto", "images", "coco", "yolo", "jsonl", "csv"]


class AuditEntry(BoundaryModel):
    """One staged sample with source-relative identity and optional reviewed annotation."""

    file: FileItem
    split: SplitName | None = None
    annotations: tuple[AnnotationRecord, ...] = ()
    group: str | None = None


class AuditImport(BoundaryModel):
    """Bind safe staged files to the detected interchange format."""

    format: AuditFormat
    entries: tuple[AuditEntry, ...]


class AuditRecord(BoundaryModel):
    """Document the explicit JSONL/CSV vocabulary; reject misspelled input fields."""

    path: str | None = None
    text: str | None = None
    split: SplitName | None = None
    label: str | None = None
    group: str | None = None


class AuditRequest(BoundaryModel):
    """Select local input and optional CI gates without loading application settings."""

    path: Path
    format: AuditFormat = "auto"
    fail_under: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    fail_on_leakage: bool = False


class AuditResult(BoundaryModel):
    """Expose stable identities, measured scores and explicit split coverage to CI."""

    schema_version: Literal[1] = 1
    format: AuditFormat
    quality: QualityView
    leakage: LeakageReport
    splits: dict[str, int]
    unassigned_count: int
    leakage_status: Literal["checked", "insufficient_splits", "incomplete_splits"]
    gate_failures: tuple[str, ...] = ()
