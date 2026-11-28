# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Frozen inputs and separate internal and public views of release transparency evidence."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, JsonValue

from datakeel.core.models import BoundaryModel
from datakeel.core.release_evidence_sign import ApprovedUrls, HexDigest, ReleaseIdentity
from datakeel.core.release_evidence_sign_json import DOCUMENT_LIMIT

AttachmentName = Annotated[
    str, Field(pattern=r"^[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,94}[A-Za-z0-9_-])?$")
]
Status = Literal["measured", "declared", "missing"]
MAX_FACTS = 1000


class ProviderField(StrEnum):
    """Explicitly publishable fields of the provider declaration, grouped by template section."""

    PROVIDER_NAME = "provider_name"
    MODEL_NAME = "model_name"
    MODEL_VERSION = "model_version"
    TRAINING_STAGE = "training_stage"
    TRAINING_WINDOW = "training_window"
    TRAINING_USE = "training_use"
    TRAINING_SCALE_BY_MODALITY = "training_scale_by_modality"
    UPDATE_REASON = "update_reason"
    PUBLIC_DATASETS = "public_datasets"
    PRIVATE_DATASETS = "private_datasets"
    WEB_COLLECTION = "web_collection"
    CRAWLER_NAMES = "crawler_names"
    COLLECTION_WINDOW = "collection_window"
    WEB_TOP_DOMAINS = "web_top_domains"
    USER_DATA = "user_data"
    SYNTHETIC_DATA = "synthetic_data"
    SYNTHETIC_USE = "synthetic_use"
    OTHER_SOURCES = "other_sources"
    SOURCE_AUTHORIZATION = "source_authorization"
    PUBLIC_SOURCE_URL = "public_source_url"
    PROCESSING = "processing"
    RIGHTS_RESERVATIONS = "rights_reservations"
    ILLEGAL_CONTENT_MEASURES = "illegal_content_measures"


class EvidenceAttachment(BoundaryModel):
    """Identify the local attachment bytes that corroborate a provider's declaration."""

    name: AttachmentName
    sha256: HexDigest


class ProviderClaim(BoundaryModel):
    """A deliberately public field value and an optional internal evidence reference."""

    field: ProviderField
    value: str = Field(min_length=1, max_length=2048)
    attachment: AttachmentName | None = None


class CrawlDomain(BoundaryModel):
    """A provider's frozen collected volume for one distinct domain."""

    domain: str = Field(min_length=1, max_length=253)
    collected_bytes: int = Field(gt=0)


class CrawlInventory(BoundaryModel):
    """The independent denominator lets a reviewer identify partial exports."""

    total_domains: int = Field(gt=0)
    sme: bool
    domains: tuple[CrawlDomain, ...] = Field(max_length=50_000)


class ProviderDeclaration(ReleaseIdentity):
    """Scope one operator-supplied declaration to the immutable release."""

    claims: tuple[ProviderClaim, ...] = Field(default=(), max_length=MAX_FACTS)
    crawl_inventory: CrawlInventory | None = None


class ReceiptMeasurements(BoundaryModel):
    """Totals observed in the independent frozen recipient records."""

    sha256: HexDigest
    file_count: int = Field(ge=0)
    annotation_count: int = Field(ge=0)
    label_count: int = Field(ge=0)


class ProjectionInputs(BoundaryModel):
    """Use original local document bytes and a separately supplied publication allowlist."""

    declaration: bytes | None = Field(default=None, max_length=DOCUMENT_LIMIT)
    datasheet: bytes | None = Field(default=None, max_length=DOCUMENT_LIMIT)
    croissant: bytes | None = Field(default=None, max_length=DOCUMENT_LIMIT)
    attachments: tuple[EvidenceAttachment, ...] = Field(default=(), max_length=MAX_FACTS)
    approved_public_urls: ApprovedUrls = ()
    record_measurements: ReceiptMeasurements | None = None


class EvidenceFact(BoundaryModel):
    """Locate each observation, assertion or gap in the original evidence bytes."""

    fact_id: str
    status: Status
    field: str
    value: JsonValue = None
    source: str | None = None
    evidence_sha256: HexDigest | None = None
    source_fact_id: str | None = None
    source_type: str | None = None
    source_id: str | None = None
    recorded_at: AwareDatetime | None = None
    corroboration: EvidenceAttachment | None = None
    reason: str | None = None


class EvidenceIndex(BoundaryModel):
    """Internal evidence includes original source coordinates and declared publication scope."""

    format_version: Literal["datakeel-evidence-index/v1"] = "datakeel-evidence-index/v1"
    dataset_id: str
    version_id: str
    release_id: str
    facts: tuple[EvidenceFact, ...] = Field(max_length=MAX_FACTS)
    attachments: tuple[EvidenceAttachment, ...] = Field(max_length=MAX_FACTS)


class DraftFact(BoundaryModel):
    """Expose only reviewed field values, stable citations and controlled gap descriptions."""

    fact_id: str
    status: Status
    field: str
    value: str | int | tuple[str, ...] | None
    evidence_sha256: HexDigest | None
    reason: str | None


class TemplateReference(BoundaryModel):
    """Pin the English AI Office template artifacts identified in the research."""

    article: Literal["53(1)(d)"] = "53(1)(d)"
    edition: Literal["2025-07-24/en"] = "2025-07-24/en"
    notice_url: str = "https://ec.europa.eu/newsroom/dae/redirection/document/118480"
    notice_sha256: HexDigest = "be6cdf10131c3fd9eb9265e592b23609fd7df2d2c9692517017f739188d408be"
    form_url: str = "https://ec.europa.eu/newsroom/dae/redirection/document/118578"
    form_sha256: HexDigest = "ec803008a5263a485146b24497a3445e2ea32f8b73f818e67652ad70de40f09b"


class TransparencyDraft(BoundaryModel):
    """A provider-review draft with precise, individually attributable gaps."""

    format_version: Literal["datakeel-transparency-draft/v1"] = "datakeel-transparency-draft/v1"
    template: TemplateReference = TemplateReference()
    status: Literal["draft_with_gaps", "draft_for_review"]
    missing_fields: tuple[ProviderField, ...]
    facts: tuple[DraftFact, ...] = Field(max_length=MAX_FACTS)


class TransparencyEvidence(BoundaryModel):
    """Return the two independently serializable views to the offline CLI."""

    index: EvidenceIndex
    draft: TransparencyDraft
