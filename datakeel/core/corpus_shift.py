# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Explicit public metadata and limits for a local corpus-shift scan."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from datakeel.core.models import BoundaryModel

MAX_LINE_BYTES = 1_048_576
MAX_GROUPS = 128
MAX_CATEGORIES = 256

type PublicSlug = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")]
type Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
type CorpusFormat = Literal["sft", "instruction", "preference"]
type CorpusOrigin = Literal["human", "synthetic", "mixed", "unknown"]


class ShiftFileReceipt(BoundaryModel):
    """Bind a verified file digest to its publisher-declared public aliases."""

    sha256: Sha256
    format: CorpusFormat
    source: PublicSlug = "unknown"
    revision: PublicSlug = "unknown"
    origin: CorpusOrigin = "unknown"
    generator: PublicSlug = "unknown"
    category: PublicSlug = "unknown"
    language: PublicSlug = "unknown"
    task: PublicSlug = "unknown"


class ShiftFile(ShiftFileReceipt):
    """Select the local file whose bytes must match the declared digest."""

    path: str = Field(min_length=1, max_length=4096)


class ShiftManifest(BoundaryModel):
    """Pin a snapshot, its row category vocabulary, and optional lineage declarations."""

    version: PublicSlug
    generation: PublicSlug = "unknown"
    parent_sha256: Sha256 | None = None
    policy: PublicSlug = "unknown"
    categories: tuple[PublicSlug, ...] = Field(default=(), max_length=MAX_CATEGORIES - 2)
    files: tuple[ShiftFile, ...] = Field(max_length=1024)

    @model_validator(mode="after")
    def validate_categories(self) -> Self:
        """Keep reserved buckets distinct from declared classes in every snapshot."""
        vocabulary = set(self.categories)
        if vocabulary & {"overflow", "unknown"} or len(vocabulary) != len(self.categories):
            msg = "Row categories must be distinct public aliases outside the reserved buckets"
            raise ValueError(msg)
        if any(file.category == "overflow" for file in self.files):
            msg = "A file category cannot claim the reserved overflow bucket"
            raise ValueError(msg)
        return self


class ShiftConfig(BoundaryModel):
    """Freeze the independent-document threshold, local scratch budget and review limit."""

    min_documents: int = Field(default=30, ge=1)
    max_scratch_bytes: int = Field(default=512 * 1024 * 1024, ge=1, le=2**40)
    witness_limit: int = Field(default=8, ge=0, le=32)
