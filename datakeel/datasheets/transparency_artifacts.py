# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Read frozen datasheet and Croissant evidence without dereferencing any document links."""

from __future__ import annotations

import hashlib
from collections import Counter
from datetime import datetime
from typing import TYPE_CHECKING, Annotated, cast
from urllib.parse import quote

from pydantic import AwareDatetime, BeforeValidator, Field

from datakeel.core.datasheet_models import DatasheetDocument, DatasheetFact
from datakeel.core.errors import ValidationError
from datakeel.core.models import JsonDocument
from datakeel.core.release_evidence_facts import MAX_FACTS, EvidenceFact
from datakeel.core.release_evidence_sign_json import parse_document
from datakeel.datasheets.transparency_links import validate_croissant_links

if TYPE_CHECKING:
    from pydantic import JsonValue

    from datakeel.core.delivery_models import DeliveryManifest


def _decode_record_time(value: object) -> object:
    # DatasheetFact's before-validator materializes the JSON object as Python values.
    # Decode its ISO wire timestamp before strict validation by the existing fact model.
    if not isinstance(value, dict):
        return value
    fact = cast("dict[str, object]", value)
    raw = fact.get("recorded_at")
    if not isinstance(raw, str):
        msg = "Recorded fact time must be an ISO timestamp"
        raise ValidationError(msg)
    return {**fact, "recorded_at": datetime.fromisoformat(raw)}


class _FrozenDatasheet(DatasheetDocument):
    # A partial input must never manufacture a document ID or consult the clock.
    id: str = Field(min_length=1)
    created_at: AwareDatetime = Field()
    facts: tuple[Annotated[DatasheetFact, BeforeValidator(_decode_record_time)], ...] = Field(
        max_length=MAX_FACTS
    )


def datasheet_facts(manifest: DeliveryManifest, raw: bytes) -> list[EvidenceFact]:
    """Index recorded fact values with stable IDs and exact document provenance, privately."""
    sheet = parse_document(_FrozenDatasheet, raw)
    if (sheet.dataset_id, sheet.version_id) != (manifest.dataset_id, manifest.source_version):
        msg = "Datasheet belongs to a different dataset or version"
        raise ValidationError(msg)
    if len({fact.id for fact in sheet.facts}) != len(sheet.facts):
        msg = "Duplicate datasheet fact ID"
        raise ValidationError(msg)
    digest = hashlib.sha256(raw).hexdigest()
    return [
        EvidenceFact(
            fact_id=f"datasheet.{fact.id}",
            status="declared",
            field=fact.field,
            value=fact.value,
            source="datasheet.json",
            source_fact_id=fact.id,
            source_type=fact.source_type,
            source_id=fact.source_id,
            recorded_at=fact.recorded_at,
            evidence_sha256=digest,
        )
        for fact in sheet.facts
    ]


def _distribution(value: JsonValue) -> Counter[tuple[str, str]]:
    if not isinstance(value, list):
        msg = "Croissant requires a frozen distribution inventory"
        raise ValidationError(msg)
    inventory: Counter[tuple[str, str]] = Counter()
    for item in value:
        if not isinstance(item, dict) or item.get("@type") != "cr:FileObject":
            msg = "Expected a Croissant FileObject"
            raise ValidationError(msg)
        digest, size = item.get("sha256"), item.get("contentSize")
        if not isinstance(digest, str) or not isinstance(size, str):
            msg = "Croissant FileObject lacks a digest or content size"
            raise ValidationError(msg)
        inventory[(digest, size)] += 1
    return inventory


def croissant_facts(manifest: DeliveryManifest, raw: bytes) -> list[EvidenceFact]:
    """Match the Datakeel export's logical dataset, pinned version and distribution multiset."""
    parsed = parse_document(JsonDocument, raw)
    validate_croissant_links(parsed)
    document = parsed.root
    if (
        document.get("@type") != "sc:Dataset"
        or document.get("@id") != f"datasets/{quote(manifest.dataset_id, safe='')}"
        or document.get("version") != manifest.source_version
        or document.get("conformsTo") != "http://mlcommons.org/croissant/1.1"
    ):
        msg = "Croissant dataset, version or format does not match this release"
        raise ValidationError(msg)
    inventory = _distribution(document.get("distribution"))
    expected = Counter((file.sha256, f"{file.size} B") for file in manifest.files)
    if inventory != expected:
        msg = "Croissant distribution does not match delivery hashes and sizes"
        raise ValidationError(msg)
    return [
        EvidenceFact(
            fact_id="croissant.distribution_count",
            status="measured",
            field="distribution_count",
            value=inventory.total(),
            source="croissant.json",
            evidence_sha256=hashlib.sha256(raw).hexdigest(),
        )
    ]
