# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise offline statement provenance and the strictly public field projection."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

import pytest
from pydantic import JsonValue, ValidationError

from datakeel.core.datasheet_models import DatasheetDocument, DatasheetFact
from datakeel.core.delivery_models import DeliveryFile, DeliveryManifest
from datakeel.core.release_evidence_facts import (
    EvidenceAttachment,
    ProjectionInputs,
    ProviderField,
    ReceiptMeasurements,
    TransparencyEvidence,
)
from datakeel.datasheets.transparency import build_transparency

_DIGEST = "1" * 64
_FROZEN = datetime(2025, 5, 10, tzinfo=UTC)


@pytest.fixture
def manifest() -> DeliveryManifest:
    """Generate a pinned release containing free-form internal metadata."""
    entry = DeliveryFile(
        path="files/private-object",
        size=8,
        sha256=_DIGEST,
        media_type="image/png",
        source_version="v1",
        lineage_refs=("v1",),
        annotation_count=2,
        label_count=3,
    )
    return DeliveryManifest(
        dataset_id="internal-dataset",
        source_version="v1",
        release_id="internal-release",
        tag="v1",
        files=(entry,),
        file_count=1,
        total_bytes=8,
        lineage=(),
        manifest_sha256=_DIGEST,
        metadata={"license": "private license agreement"},
    )


def _declaration(*claims: dict[str, str], **extra: JsonValue) -> bytes:
    return json.dumps(
        {
            "dataset_id": "internal-dataset",
            "release_id": "internal-release",
            "version_id": "v1",
            "claims": claims,
            **extra,
        }
    ).encode()


def _sheet() -> DatasheetDocument:
    fact = DatasheetFact(
        id="fact-7",
        chapter="collection",
        field="metadata.owner",
        source_type="metadata",
        source_id="private-source",
        value="private owner",
        recorded_at=_FROZEN,
    )
    return DatasheetDocument(
        id="private-document",
        dataset_id="internal-dataset",
        version_id="v1",
        facts=(fact,),
        sections=(),
        created_at=_FROZEN,
    )


def _croissant(**overrides: JsonValue) -> bytes:
    return json.dumps(
        {
            "@type": "sc:Dataset",
            "@id": "datasets/internal-dataset",
            "version": "v1",
            "conformsTo": "http://mlcommons.org/croissant/1.1",
            "@context": "https://never.internal",
            "distribution": [
                {
                    "@type": "cr:FileObject",
                    "name": "private object",
                    "sha256": _DIGEST,
                    "contentSize": "8 B",
                    "contentUrl": "files/offline-payload",
                }
            ],
            **overrides,
        }
    ).encode()


def test_missing_declarations_and_private_artifacts(manifest: DeliveryManifest) -> None:
    """Measure inventory, preserve original citations and keep all raw artifact text internal."""
    sheet = _sheet().model_dump_json().encode()
    croissant = _croissant()
    declared = _declaration(
        {"field": "model_name", "value": "Example model"},
        {"field": "source_authorization", "value": "License reviewed"},
    )
    inputs = ProjectionInputs(
        declaration=declared,
        datasheet=sheet,
        croissant=croissant,
        record_measurements=ReceiptMeasurements(
            sha256="2" * 64,
            file_count=1,
            annotation_count=2,
            label_count=3,
        ),
    )
    evidence = build_transparency(manifest, _DIGEST, inputs)
    assert build_transparency(manifest, _DIGEST, inputs) == evidence
    public = {fact.fact_id: fact for fact in evidence.draft.facts}
    assert evidence.draft.status == "draft_with_gaps"
    assert public["manifest.release_file_count"].value == 1
    assert public["manifest.release_image_file_count"].value == 1
    assert public["manifest.release_bytes"].status == "measured"
    assert public["provider.model_name"].status == "declared"
    assert public["provider.model_name"].evidence_sha256 == hashlib.sha256(declared).hexdigest()
    assert public["provider.training_window"].status == "missing"
    assert (
        public["provider.source_authorization"].reason
        == "Supporting evidence attachment was not supplied."
    )
    assert {"source_authorization", "training_window"} <= set(evidence.draft.missing_fields)
    wire = evidence.draft.model_dump_json()
    assert all(
        term not in wire
        for term in (
            "private owner",
            "private-source",
            "private object",
            "internal-",
            "localhost",
            "never.internal",
            "fact-7",
        )
    )
    _check_internal_evidence(evidence, sheet, croissant)


def _check_internal_evidence(
    evidence: TransparencyEvidence, sheet: bytes, croissant: bytes
) -> None:
    internal = {fact.fact_id: fact for fact in evidence.index.facts}
    assert internal["datasheet.fact-7"].evidence_sha256 == hashlib.sha256(sheet).hexdigest()
    assert internal["datasheet.fact-7"].source_fact_id == "fact-7"
    assert internal["datasheet.fact-7"].source_id == "private-source"
    assert internal["datasheet.fact-7"].source_type == "metadata"
    assert internal["datasheet.fact-7"].recorded_at == _FROZEN
    assert internal["datasheet.fact-7"].value == "private owner"
    assert internal["datasheet.fact-7"].status == "declared"
    assert internal["records.annotation_count"].value == 2
    assert internal["records.label_count"].evidence_sha256 == "2" * 64
    assert (
        internal["croissant.distribution_count"].evidence_sha256
        == hashlib.sha256(croissant).hexdigest()
    )


def test_all_declared_material_is_a_review_draft(manifest: DeliveryManifest) -> None:
    """Fully populated evidence can advance only to provider review."""
    special = {
        ProviderField.TRAINING_WINDOW: "2025-01-01 to 2025-05-10",
        ProviderField.SYNTHETIC_USE: "cleaning_only",
        ProviderField.WEB_COLLECTION: "none",
    }
    optional = {
        ProviderField.WEB_TOP_DOMAINS,
        ProviderField.CRAWLER_NAMES,
        ProviderField.COLLECTION_WINDOW,
        ProviderField.PUBLIC_SOURCE_URL,
    }
    declared = _declaration(
        *(
            {"field": field, "value": special.get(field, "Example"), "attachment": "record"}
            for field in ProviderField
            if field not in optional
        )
    )
    evidence = build_transparency(
        manifest,
        _DIGEST,
        ProjectionInputs(
            declaration=declared,
            attachments=(EvidenceAttachment(name="record", sha256=_DIGEST),),
        ),
    )
    assert evidence.draft.status == "draft_for_review"
    assert evidence.draft.missing_fields == ()
    auth = next(fact for fact in evidence.index.facts if fact.field == "source_authorization")
    assert auth.status == "declared"
    assert auth.corroboration == EvidenceAttachment(name="record", sha256=_DIGEST)


@pytest.mark.parametrize(
    "value",
    [
        "http://example.org/a",
        "https://docs.company.internal/a",
        "https://localhost/a",
        "https://who@example.org/file",
        "https://example.org/a?secret=value",
        "https://example.org/%2e%2e/file",
        "https://example.org/a#token",
        "https://example.org/../file",
        "https://example.org:443/a",
        "https://example.org/a\n",
    ],
)
def test_unsafe_links_refused_even_when_on_allowlist(
    manifest: DeliveryManifest, value: str
) -> None:
    """A provider cannot opt credentials, local domains or ambiguous locators into the draft."""
    raw = _declaration({"field": "public_source_url", "value": value})
    with pytest.raises(ValueError, match="Unsafe"):
        build_transparency(
            manifest, _DIGEST, ProjectionInputs(declaration=raw, approved_public_urls=(value,))
        )


def test_exact_publication_approval(manifest: DeliveryManifest) -> None:
    """Only the requested public document is approved by a separate exact URL."""
    url = "https://example.org/catalog/corpus"
    raw = _declaration({"field": "public_source_url", "value": url})
    with pytest.raises(ValueError, match="independent"):
        build_transparency(
            manifest,
            _DIGEST,
            ProjectionInputs(declaration=raw, approved_public_urls=("https://example.org",)),
        )
    result = build_transparency(
        manifest, _DIGEST, ProjectionInputs(declaration=raw, approved_public_urls=(url,))
    )
    assert url in result.draft.model_dump_json()


@pytest.mark.parametrize(
    "value",
    ["See docs.company.internal", "Datakeel certified", "see /tmp/object", "user@example.org"],
)
def test_reject_locators_and_certification_in_public_prose(
    manifest: DeliveryManifest, value: str
) -> None:
    """Free-text review fields cannot import file paths, unsupported claims or covert URLs."""
    raw = _declaration({"field": "processing", "value": value})
    with pytest.raises(ValueError, match="Public claim"):
        build_transparency(manifest, _DIGEST, ProjectionInputs(declaration=raw))


@pytest.mark.parametrize(
    "changes", [{"version_id": "swapped"}, {"dataset_id": "swapped"}, {"release_id": "swapped"}]
)
def test_explicit_provider_scope(manifest: DeliveryManifest, changes: dict[str, str]) -> None:
    """Scope provider statements to all three identities independently."""
    with pytest.raises(ValueError, match="different dataset"):
        build_transparency(manifest, _DIGEST, ProjectionInputs(declaration=_declaration(**changes)))


def test_ambiguous_or_unknown_provider_claims(manifest: DeliveryManifest) -> None:
    """Reject injected fields, unbound evidence references, duplicate fields and excess claims."""
    claim = {"field": "model_name", "value": "Model"}
    for raw in (
        _declaration({**claim, "attachment": "absent"}),
        _declaration(claim, claim),
        _declaration({"field": "internal_note", "value": "not public"}),
        _declaration({"field": "training_window", "value": "2025-02-01 to 2025-01-31"}),
        _declaration({"field": "synthetic_use", "value": "not sure"}),
        _declaration(claim).replace(b'"claims":', b'"claims":[], "claims":'),
        _declaration(*([claim] * 1001)),
    ):
        with pytest.raises(ValueError, match=r".+"):
            build_transparency(manifest, _DIGEST, ProjectionInputs(declaration=raw))
    with pytest.raises(ValidationError):
        ProjectionInputs(declaration=b" " * (4 * 1024 * 1024 + 1))


def test_frozen_artifact_binding_and_unique_facts(manifest: DeliveryManifest) -> None:
    """Reject mismatched frozen identities, distribution contents and colliding source IDs."""
    for raw in (
        _croissant(version="1"),
        _croissant(**{"@id": "datasets/other"}),
        _croissant(distribution=[]),
        _croissant(distribution=[{"@type": "cr:FileObject"}]),
    ):
        with pytest.raises(ValueError, match="Croissant"):
            build_transparency(manifest, _DIGEST, ProjectionInputs(croissant=raw))
    for sheet in (
        _sheet().model_copy(update={"facts": _sheet().facts * 2}),
        _sheet().model_copy(update={"version_id": "other"}),
        _sheet().model_copy(update={"dataset_id": "other"}),
    ):
        with pytest.raises(ValueError, match=r"datasheet|Datasheet"):
            build_transparency(
                manifest, _DIGEST, ProjectionInputs(datasheet=sheet.model_dump_json().encode())
            )


@pytest.mark.parametrize(
    ("sme", "expected"),
    [(False, ("d00.example.org", "d01.example.org")), (True, ("d00.example.org",))],
)
def test_real_domain_rank_and_incomplete_denominator(
    manifest: DeliveryManifest,
    *,
    sme: bool,
    expected: tuple[str, ...],
) -> None:
    """Rank by collected volume with a stable tiebreak and disclose a missing denominator."""
    domains: list[JsonValue] = [
        {"domain": f"d{i:02}.example.org", "collected_bytes": 10 if i < 2 else 1}
        for i in reversed(range(20))
    ]
    claim = {"field": "web_collection", "value": "News articles"}
    allow = tuple(f"https://{host}" for host in expected)
    inventory: dict[str, JsonValue] = {
        "total_domains": len(domains),
        "sme": sme,
        "domains": domains,
    }
    raw = _declaration(claim, crawl_inventory=inventory)
    evidence = build_transparency(
        manifest, _DIGEST, ProjectionInputs(declaration=raw, approved_public_urls=allow)
    )
    domain_fact = next(f for f in evidence.draft.facts if f.field == "web_top_domains")
    assert domain_fact.status == "declared"
    assert domain_fact.value == expected
    assert domain_fact.evidence_sha256 == hashlib.sha256(raw).hexdigest()
    assert "d19.example.org" not in evidence.draft.model_dump_json()
    assert {"crawler_names", "collection_window"} <= set(evidence.draft.missing_fields)
    for partial in (
        _declaration(claim),
        _declaration(claim, crawl_inventory={**inventory, "total_domains": 21}),
    ):
        draft = build_transparency(manifest, _DIGEST, ProjectionInputs(declaration=partial)).draft
        assert "web_top_domains" in draft.missing_fields
        assert draft.status == "draft_with_gaps"
    with pytest.raises(ValueError, match="publication approval"):
        build_transparency(manifest, _DIGEST, ProjectionInputs(declaration=raw))


def test_domain_inputs_cannot_override_observed_rank(manifest: DeliveryManifest) -> None:
    """Reject a caller-selected ranking and inconsistent population counts."""
    web = {"field": "web_collection", "value": "News"}
    domain = {"domain": "example.org", "collected_bytes": 2}
    for raw in (
        _declaration(web, {"field": "web_top_domains", "value": "Example"}),
        _declaration(
            web, crawl_inventory={"total_domains": 2, "sme": False, "domains": [domain, domain]}
        ),
        _declaration(
            {"field": "web_collection", "value": "none"},
            crawl_inventory={"total_domains": 1, "sme": True, "domains": [domain]},
        ),
    ):
        with pytest.raises(ValueError, match=r"domain|Domain|Crawl"):
            build_transparency(manifest, _DIGEST, ProjectionInputs(declaration=raw))


def test_sme_thousand_domain_ceiling(manifest: DeliveryManifest) -> None:
    """A complete SME inventory whose top five percent exceeds 1,000 discloses exactly 1,000."""
    domains: list[JsonValue] = [
        {"domain": f"d{i}.example.org", "collected_bytes": i + 1} for i in range(20_001)
    ]
    raw = _declaration(
        {"field": "web_collection", "value": "Articles"},
        crawl_inventory={"total_domains": len(domains), "sme": True, "domains": domains},
    )
    expected = tuple(f"d{i}.example.org" for i in range(20_000, 19_000, -1))
    inputs = ProjectionInputs(
        declaration=raw, approved_public_urls=tuple(f"https://{host}" for host in expected)
    )
    draft = build_transparency(manifest, _DIGEST, inputs).draft
    assert next(f.value for f in draft.facts if f.field == "web_top_domains") == expected


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("url", "https://dataset.internal/corpus"),
        ("contentUrl", "http://localhost/file"),
        ("dcat:downloadURL", "file:///private/file"),
        ("https://schema.org/contentUrl", "https://user@example.org/file"),
        ("contentUrl", "//mirror.example.org/private"),
        ("contentUrl", "https://example.org/%2e%2e/storage"),
        ("contentUrl", "%2F%2Fexample.org/private"),
        ("downloadUrl", "https://example.org/archive?credentials=value"),
        ("downloadUrl", "https://example.org/archive#private"),
        ("accessURL", {"@id": "s3://bucket/private-object"}),
        ("contentUrl", "https://[::1]/data"),
        ("alias", "http://localhost/export"),
    ],
)
def test_private_croissant_downloads_refused(
    manifest: DeliveryManifest, key: str, value: JsonValue
) -> None:
    """Reject embedded source links including JSON-LD names, aliases and nested download fields."""
    raw = _croissant(
        **{"@context": {"alias": {"@id": "schema:contentUrl"}}},
        recordSet=[{"field": [{"source": {key: value}}]}],
    )
    with pytest.raises(ValueError, match=r"Unsafe|Invalid"):
        build_transparency(manifest, _DIGEST, ProjectionInputs(croissant=raw))


@pytest.mark.parametrize(
    "value",
    [
        "https://example.org/api/datasets/r%C3%A9sum%C3%A9/files/first%20photo",
        "files/example%20data",
        "files/abc%2F123",
        "urn:datakeel:file:f-1",
        "#file-1",
    ],
)
def test_inert_vocabulary_and_safe_source_addresses(manifest: DeliveryManifest, value: str) -> None:
    """Accept safe source addresses and retain their original bytes only in internal evidence."""
    raw = _croissant(
        url=value,
        recordSet=[{"field": [{"source": {"sc:contentUrl": value}}]}],
        **{"@context": {"@vocab": "http://localhost/namespace/"}},
    )
    draft = build_transparency(manifest, _DIGEST, ProjectionInputs(croissant=raw)).draft
    assert value not in draft.model_dump_json()


@pytest.mark.parametrize("location", ["dataset", "distribution"])
def test_exporter_private_source_locators(manifest: DeliveryManifest, location: str) -> None:
    """Reject the exporter's localhost fallback at both standard physical source coordinates."""
    raw = (
        _croissant(url="http://localhost/api/datasets/demo")
        if location == "dataset"
        else _croissant().replace(b"files/offline-payload", b"http://localhost/file/download")
    )
    with pytest.raises(ValueError, match="Unsafe Croissant"):
        build_transparency(manifest, _DIGEST, ProjectionInputs(croissant=raw))
