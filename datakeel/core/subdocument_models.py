# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Versioned contracts for the local subdocument evidence ledger and its sidecar report."""

from typing import Literal, Self

from pydantic import Field, model_validator

from datakeel.core.models import BoundaryModel


class SubdocumentRequest(BoundaryModel):
    """Freeze normalization, scan limits, scratch budget and presentation limits."""

    profile: Literal["strict-v1"] = "strict-v1"
    min_unit_chars: int = Field(default=32, ge=1, le=1_048_576)
    max_unit_chars: int = Field(default=65_536, ge=1, le=1_048_576)
    max_line_bytes: int = Field(default=1_048_576, ge=1, le=16_777_216)
    scratch_cache_kib: int = Field(default=2_048, ge=64, le=16_384)
    max_scratch_bytes: int = Field(default=512 * 1024 * 1024, ge=1, le=2**40)
    group_sample_limit: int = Field(default=16, ge=0, le=100)
    witness_limit: int = Field(default=4, ge=0, le=32)

    @model_validator(mode="after")
    def check_length_range(self) -> Self:
        """Require a nonempty interval of eligible character lengths."""
        if self.min_unit_chars > self.max_unit_chars:
            msg = "min_unit_chars must not exceed max_unit_chars"
            raise ValueError(msg)
        return self


class SubdocumentWitness(BoundaryModel):
    """Locate a half-open Unicode span in one decoded field of a frozen JSONL revision."""

    file_id: str
    revision: str
    line: int
    line_sha256: str
    field: str
    start: int
    end: int


class SubdocumentLedgerRow(BoundaryModel):
    """Record one occurrence of a globally repeated unit."""

    group_id: str
    witness: SubdocumentWitness


class SubdocumentGroup(BoundaryModel):
    """Summarize a sampled group and bounded witnesses in deterministic order."""

    group_id: str
    kind: Literal["prose", "code"]
    occurrences: int
    sources: int
    cross_source_pairs: int
    preview: str
    witnesses: tuple[SubdocumentWitness, ...]


class SubdocumentCounts(BoundaryModel):
    """Measure equality for indexed units, including all occurrences in repeated groups."""

    indexed_units: int
    distinct_units: int
    duplicate_groups: int
    duplicate_occurrences: int
    cross_source_groups: int
    cross_source_occurrences: int
    cross_source_pairs: int
    samples: tuple[SubdocumentGroup, ...]
    ledger_sha256: str
    ledger_rows: int


class SubdocumentCoverage(BoundaryModel):
    """Account for every physical line and each selected nonempty unit in a source."""

    records: int
    parsed_records: int
    malformed_records: int
    oversized_lines: int
    short_units: int
    oversized_units: int
    unclosed_fences: int
    eligible_units: int
    scratch_skipped_units: int


class SubdocumentSourceReport(BoundaryModel):
    """Bind byte length, content revision and scan coverage to the caller's source ID."""

    file_id: str
    sha256: str
    size_bytes: int
    coverage: SubdocumentCoverage


class SubdocumentReport(BoundaryModel):
    """Bind evidence to the full request, ordered source manifest and scan completeness."""

    schema_version: Literal["1"] = "1"
    request: SubdocumentRequest
    sources: tuple[SubdocumentSourceReport, ...]
    complete: bool
    counts: SubdocumentCounts
    scratch_bytes: int
