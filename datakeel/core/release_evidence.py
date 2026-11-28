# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Offline release evidence request boundaries and safe operator-facing failures."""

from pathlib import Path

from pydantic import AwareDatetime, Field

from datakeel.core.errors import ValidationError
from datakeel.core.models import BoundaryModel
from datakeel.core.release_evidence_facts import AttachmentName

MAX_ATTACHMENTS = 128


class EvidenceInputError(ValidationError):
    """A fixed diagnostic suitable for an offline CLI receipt."""


class AttachmentInput(BoundaryModel):
    """Give an external file a stable name independent of its local path."""

    name: AttachmentName
    path: Path


class CreateEvidence(BoundaryModel):
    """Freeze every operator input needed to construct the two signed views."""

    package: Path
    sidecar: Path
    private_key: Path
    frozen_at: AwareDatetime
    parent_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    datasheet: Path | None = None
    croissant: Path | None = None
    declaration: Path | None = None
    attachments: tuple[AttachmentInput, ...] = Field(default=(), max_length=MAX_ATTACHMENTS)
    approved_public_urls: tuple[str, ...] = Field(default=(), max_length=1000)
    review_evidence: AttachmentName | None = None
    publication_evidence: AttachmentName | None = None


class VerifyEvidence(BoundaryModel):
    """Keep recipient expectations independent of bytes supplied by a publisher."""

    package: Path
    sidecar: Path
    trust: Path
    expected_release: str = Field(min_length=1)
    expected_dataset: str | None = None
    expected_version: str | None = None
