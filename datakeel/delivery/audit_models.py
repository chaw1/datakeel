# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Frozen local audit inputs and deterministic, portable result contracts."""

import re
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, ValidationInfo, field_validator, model_validator

from datakeel.core.annotation_models import AnnotationRecord
from datakeel.core.models import BoundaryModel, FileItem
from datakeel.core.training_models import LeakageKind, LeakageReport, SplitName
from datakeel.quality.models import QualityView

AuditFormat = Literal[
    "auto", "images", "coco", "yolo", "jsonl", "csv", "parquet", "fiftyone", "hf-imagefolder"
]
LeakageCoverage = Literal["checked", "insufficient_splits", "incomplete_splits"]
FindingRule = Literal["leakage.exact", "leakage.image", "leakage.text", "leakage.group"]
RecheckStatus = Literal["still_present", "no_longer_present", "new", "not_comparable"]
AbsenceReason = Literal["single_split", "content_absent", "not_matched"]


def validate_local_parquet_path(value: str) -> None:
    """Reject URI and network path syntax before any filesystem access or path normalization."""
    if (
        not value
        or "\x00" in value
        or "\\" in value
        or value.startswith("//")
        or re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:", value)
    ):
        message = "Parquet audit requires local paths without URI, drive or network prefixes"
        raise ValueError(message)


class ParquetAuditOptions(BoundaryModel):
    """Select source columns and bound the total rows and decoded payload across all shards."""

    text_column: str | None = None
    path_column: str | None = None
    split_column: str | None = None
    label_column: str | None = None
    group_column: str | None = None
    max_records: int = Field(default=10_000, gt=0, strict=True)
    max_decoded_bytes: int = Field(default=64 * 1024 * 1024, gt=0, strict=True)

    @model_validator(mode="after")
    def validate_mapping(self) -> Self:
        """An explicit source name identifies exactly one role in the audit record."""
        if self.text_column is not None and self.path_column is not None:
            message = "Select only one Parquet content column: --text-column or --path-column"
            raise ValueError(message)
        names = (
            self.text_column,
            self.path_column,
            self.split_column,
            self.label_column,
            self.group_column,
        )
        selected = [name for name in names if name is not None]
        if any(not name.strip() for name in selected) or len(set(selected)) != len(selected):
            message = "Explicit Parquet column names must be nonblank and unique"
            raise ValueError(message)
        return self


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
    """Describe a manifest row or projected Parquet record."""

    path: str | None = None
    text: str | None = None
    split: SplitName | None = None
    label: str | None = None
    group: str | None = None


class AuditRequest(BoundaryModel):
    """Select local input and optional CI gates without loading application settings."""

    format: AuditFormat = "auto"
    path: Path
    fail_under: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    fail_on_leakage: bool = False
    leakage_only: bool = False
    parquet: ParquetAuditOptions | None = None
    baseline: Path | None = None
    fail_on_new: bool = False

    @field_validator("path", mode="before")
    @classmethod
    def validate_target(cls, value: object, info: ValidationInfo) -> object:
        """Retain the raw target spelling when checking for remote paths."""
        if info.data.get("format") == "parquet" and isinstance(value, (str, Path)):
            validate_local_parquet_path(str(value))
        return value

    @model_validator(mode="after")
    def validate_options(self) -> Self:
        """Reject options that would be silently ignored by another format or mode."""
        if self.parquet is not None and self.format != "parquet":
            message = "Parquet column and limit options require --format parquet"
            raise ValueError(message)
        if self.leakage_only and self.fail_under is not None:
            message = "--fail-under needs the quality score; remove it or --leakage-only"
            raise ValueError(message)
        if self.fail_on_new and self.baseline is None:
            message = "--fail-on-new needs an earlier receipt: add --baseline RECEIPT.json"
            raise ValueError(message)
        return self


class FindingLocation(BoundaryModel):
    """Point a reader at one sample copy; locations are shown but never compared."""

    id: str
    split: SplitName


class AuditFinding(BoundaryModel):
    """One leakage finding whose key depends only on content, never on names or line numbers.

    Exact copies of one content form one finding however many copies exist.
    """

    key: str
    rule: FindingRule
    content: tuple[str, ...]
    splits: tuple[SplitName, ...]
    locations: tuple[FindingLocation, ...]


class AuditInventory(BoundaryModel):
    """Count samples and digest the sorted ``split<TAB>sha256`` lines of the whole batch."""

    sample_count: int = Field(ge=0)
    digest: str


class AuditChecks(BoundaryModel):
    """Record the checked scope so receipts are compared only under identical checks."""

    fingerprint_version: int = Field(ge=1)
    signals: tuple[LeakageKind, ...]
    image_threshold: int = Field(ge=0, le=64)
    text_threshold: int = Field(ge=0, le=64)
    coverage: LeakageCoverage


class RecheckReason(BoundaryModel):
    """Explain why two receipts cannot be compared."""

    code: str
    detail: str


class RecheckItem(BoundaryModel):
    """State what became of one finding, where it was and is, and what to do next."""

    status: RecheckStatus
    key: str
    rule: str
    reason: AbsenceReason | None = None
    splits_before: tuple[SplitName, ...] = ()
    splits_now: tuple[SplitName, ...] = ()
    locations_before: tuple[FindingLocation, ...] = ()
    locations_now: tuple[FindingLocation, ...] = ()
    related_keys: tuple[str, ...] = ()
    note: str
    next_step: str


class RecheckSummary(BoundaryModel):
    """Count findings per recheck status."""

    still_present: int = Field(default=0, ge=0)
    no_longer_present: int = Field(default=0, ge=0)
    new: int = Field(default=0, ge=0)
    not_comparable: int = Field(default=0, ge=0)


class RecheckReport(BoundaryModel):
    """Compare this batch's findings with a baseline receipt by content key only."""

    comparable: bool
    reasons: tuple[RecheckReason, ...] = ()
    inventory: Literal["same", "different", "unknown"]
    baseline_sample_count: int | None = None
    summary: RecheckSummary
    items: tuple[RecheckItem, ...]
    next_step: str


class AuditResult(BoundaryModel):
    """Expose stable identities, measured scores and explicit split coverage to CI.

    ``quality`` is null only when the request asked for a leakage-only audit. ``recheck``
    appears only when a baseline receipt was given.
    """

    schema_version: Literal[1] = 1
    format: AuditFormat
    quality: QualityView | None
    leakage: LeakageReport
    splits: dict[str, int]
    unassigned_count: int
    leakage_status: LeakageCoverage
    findings: tuple[AuditFinding, ...]
    inventory: AuditInventory
    checks: AuditChecks
    gate_failures: tuple[str, ...] = ()
    recheck: RecheckReport | None = Field(default=None, exclude_if=lambda value: value is None)
