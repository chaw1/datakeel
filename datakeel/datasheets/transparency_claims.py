# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Constrain provider-authored public facts to their declared scope and evidence."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import date
from typing import TYPE_CHECKING

from datakeel.core.errors import ValidationError
from datakeel.core.release_evidence_facts import (
    EvidenceFact,
    ProviderDeclaration,
    ProviderField,
)
from datakeel.core.release_evidence_sign_json import parse_document
from datakeel.datasheets.transparency_domains import ranked_domains, validate_public_url

if TYPE_CHECKING:
    from datakeel.core.delivery_models import DeliveryManifest
    from datakeel.core.release_evidence_facts import (
        CrawlInventory,
        EvidenceAttachment,
        ProjectionInputs,
        ProviderClaim,
    )

_REQUIRES_RECORD = frozenset(
    {
        ProviderField.SOURCE_AUTHORIZATION,
        ProviderField.PROCESSING,
        ProviderField.RIGHTS_RESERVATIONS,
        ProviderField.ILLEGAL_CONTENT_MEASURES,
    }
)
_CRAWL_FIELDS = frozenset({ProviderField.CRAWLER_NAMES, ProviderField.COLLECTION_WINDOW})
_SYNTHETIC_USE = frozenset({"none", "training", "cleaning_only", "training_and_cleaning"})
_CERTIFICATION = re.compile(
    r"\b(?:certified|compliant|accredited)\b|已认证|已获认证|已合规|通过认证|符合标准",
    re.IGNORECASE,
)
_WINDOW = re.compile(r"(\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})")
_ADDRESS = re.compile(r"(?<![0-9])[0-9]{1,3}(?:\.[0-9]{1,3}){3}(?![0-9])")


def _public_text(value: str) -> None:
    # Public prose can name people, models and sources, but cannot embed a second URL,
    # file path, email address, markup or dotted hostname in a non-URL field.
    punctuation = " ,-'()_%+、。"
    normalized = unicodedata.normalize("NFKC", value)
    text = re.sub(r"(?<=\d)\.(?=\d)|\.(?= |$)", "", normalized)
    if (
        value.strip() != value
        or _ADDRESS.search(normalized)
        or _CERTIFICATION.search(normalized)
        or not any(c.isalnum() for c in text)
        or any(not c.isalnum() and c not in punctuation for c in text)
    ):
        msg = "Public claim contains an unsupported character or locator"
        raise ValidationError(msg)


def _validate_claim(claim: ProviderClaim, urls: tuple[str, ...]) -> None:
    if claim.field == ProviderField.PUBLIC_SOURCE_URL:
        validate_public_url(claim.value)
        if claim.value not in urls:
            msg = "Public source URL lacks independent publication approval"
            raise ValidationError(msg)
        return
    _public_text(claim.value)
    if claim.field == ProviderField.SYNTHETIC_USE and claim.value not in _SYNTHETIC_USE:
        msg = "Unknown synthetic data use"
        raise ValidationError(msg)
    if claim.field in {ProviderField.TRAINING_WINDOW, ProviderField.COLLECTION_WINDOW}:
        match = _WINDOW.fullmatch(claim.value)
        if not match or date.fromisoformat(match[1]) > date.fromisoformat(match[2]):
            msg = "Training window requires ordered ISO dates separated by ' to '"
            raise ValidationError(msg)


def _has_crawl(
    by_field: dict[ProviderField, ProviderClaim], inventory: CrawlInventory | None
) -> bool:
    web_collection = by_field.get(ProviderField.WEB_COLLECTION)
    crawling = web_collection is not None and web_collection.value.casefold() != "none"
    if not crawling and (inventory or _CRAWL_FIELDS.intersection(by_field)):
        msg = "Crawl details require an explicit web collection declaration"
        raise ValidationError(msg)
    if ProviderField.WEB_TOP_DOMAINS in by_field:
        msg = "Domain disclosure must be derived from a volume inventory"
        raise ValidationError(msg)
    return crawling


def _provider_facts(
    claims: tuple[ProviderClaim, ...],
    digest: str | None,
    inputs: ProjectionInputs,
    inventory: CrawlInventory | None = None,
) -> list[EvidenceFact]:
    by_field = {claim.field: claim for claim in claims}
    attachments = {item.name: item for item in inputs.attachments}
    if len(by_field) != len(claims) or len(attachments) != len(inputs.attachments):
        msg = "Duplicate provider field or attachment name"
        raise ValidationError(msg)
    for url in inputs.approved_public_urls:
        validate_public_url(url)
    crawling = _has_crawl(by_field, inventory)
    results: list[EvidenceFact] = []
    for field in ProviderField:
        if field == ProviderField.WEB_TOP_DOMAINS:
            if crawling:
                results.append(ranked_domains(inventory, digest, inputs.approved_public_urls))
            continue
        if field in _CRAWL_FIELDS and not crawling:
            continue
        claim = by_field.get(field)
        if claim is None:
            if field != ProviderField.PUBLIC_SOURCE_URL:
                results.append(_gap(field, digest))
            continue
        _validate_claim(claim, inputs.approved_public_urls)
        receipt = attachments.get(claim.attachment) if claim.attachment else None
        if claim.attachment and receipt is None:
            msg = "Provider field cites an unknown evidence attachment"
            raise ValidationError(msg)
        results.append(_claim_fact(claim, receipt, digest))
    return results


def _gap(field: ProviderField, digest: str | None) -> EvidenceFact:
    return EvidenceFact(
        fact_id=f"provider.{field}",
        field=field,
        status="missing",
        reason="Provider declaration omits this field.",
        source="declaration.json" if digest else None,
        evidence_sha256=digest,
    )


def _claim_fact(
    claim: ProviderClaim, receipt: EvidenceAttachment | None, digest: str | None
) -> EvidenceFact:
    if claim.field in _REQUIRES_RECORD and receipt is None:
        return _gap(claim.field, digest).model_copy(
            update={"reason": "Supporting evidence attachment was not supplied."}
        )
    return EvidenceFact(
        fact_id=f"provider.{claim.field}",
        field=claim.field,
        status="declared",
        value=claim.value,
        source="declaration.json",
        evidence_sha256=digest,
        corroboration=receipt,
    )


def provider_facts(manifest: DeliveryManifest, inputs: ProjectionInputs) -> list[EvidenceFact]:
    """Bind typed declarations to the delivery, identifying missing statements and records."""
    if inputs.declaration is None:
        return _provider_facts((), None, inputs)
    document = parse_document(ProviderDeclaration, inputs.declaration)
    if (document.dataset_id, document.version_id, document.release_id) != (
        manifest.dataset_id,
        manifest.source_version,
        manifest.release_id,
    ):
        msg = "Provider declaration belongs to a different dataset, version or release"
        raise ValidationError(msg)
    return _provider_facts(
        document.claims,
        hashlib.sha256(inputs.declaration).hexdigest(),
        inputs,
        document.crawl_inventory,
    )
