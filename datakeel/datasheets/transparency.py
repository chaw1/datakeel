# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Project verified release measurements and provider declarations into reviewable draft facts."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from datakeel.core.errors import ValidationError
from datakeel.core.release_evidence_facts import (
    DraftFact,
    EvidenceFact,
    EvidenceIndex,
    ProjectionInputs,
    ProviderField,
    ReceiptMeasurements,
    TransparencyDraft,
    TransparencyEvidence,
)
from datakeel.datasheets.transparency_artifacts import croissant_facts, datasheet_facts
from datakeel.datasheets.transparency_claims import provider_facts

if TYPE_CHECKING:
    from datakeel.core.delivery_models import DeliveryManifest

_MODALITIES = frozenset({"image", "text", "audio", "video"})


def _manifest_facts(manifest: DeliveryManifest, digest: str) -> list[EvidenceFact]:
    counts: Counter[str] = Counter()
    for item in manifest.files:
        top_level = item.media_type.partition("/")[0]
        counts[top_level if top_level in _MODALITIES else "other"] += 1
    measurements = {
        "release_file_count": manifest.file_count,
        "release_bytes": manifest.total_bytes,
        **{f"release_{kind}_file_count": count for kind, count in sorted(counts.items())},
    }
    return [
        EvidenceFact(
            fact_id=f"manifest.{field}",
            field=field,
            status="measured",
            value=value,
            source="MANIFEST.json",
            evidence_sha256=digest,
        )
        for field, value in measurements.items()
    ]


def _receipt_facts(measurements: ReceiptMeasurements) -> list[EvidenceFact]:
    values = {
        "file_count": measurements.file_count,
        "annotation_count": measurements.annotation_count,
        "label_count": measurements.label_count,
    }
    return [
        EvidenceFact(
            fact_id=f"records.{field}",
            field=field,
            value=value,
            status="measured",
            source="RECORDS.json",
            evidence_sha256=measurements.sha256,
        )
        for field, value in values.items()
    ]


def _draft_fact(fact: EvidenceFact) -> DraftFact:
    value = fact.value
    if fact.field == ProviderField.WEB_TOP_DOMAINS and isinstance(value, list):
        public_value: str | int | tuple[str, ...] | None = tuple(
            x for x in value if isinstance(x, str)
        )
        if len(public_value) != len(value):
            msg = "Expected a list of public domains"
            raise ValidationError(msg)
    elif value is None or isinstance(value, str | int):
        public_value = value
    else:
        msg = "Public fields require a scalar value"
        raise ValidationError(msg)
    return DraftFact(
        fact_id=fact.fact_id,
        status=fact.status,
        field=fact.field,
        value=public_value,
        evidence_sha256=fact.evidence_sha256,
        reason=fact.reason,
    )


def build_transparency(
    manifest: DeliveryManifest, manifest_sha256: str, inputs: ProjectionInputs
) -> TransparencyEvidence:
    """Derive both views from one checked snapshot without time, network or database state."""
    measurements = _manifest_facts(manifest, manifest_sha256)
    declarations = provider_facts(manifest, inputs)
    # Only constructed counters and vetted provider fields can flow into the public view.
    public = tuple(_draft_fact(fact) for fact in (*measurements, *declarations))
    missing = tuple(ProviderField(fact.field) for fact in declarations if fact.status == "missing")
    internal = [*measurements, *declarations]
    if inputs.record_measurements is not None:
        internal.extend(_receipt_facts(inputs.record_measurements))
    if inputs.datasheet is not None:
        internal.extend(datasheet_facts(manifest, inputs.datasheet))
    if inputs.croissant is not None:
        internal.extend(croissant_facts(manifest, inputs.croissant))
    index = EvidenceIndex(
        dataset_id=manifest.dataset_id,
        version_id=manifest.source_version,
        release_id=manifest.release_id,
        facts=tuple(internal),
        attachments=tuple(sorted(inputs.attachments, key=lambda item: item.name)),
    )
    return TransparencyEvidence(
        index=index,
        draft=TransparencyDraft(
            status="draft_with_gaps" if missing else "draft_for_review",
            missing_fields=missing,
            facts=public,
        ),
    )
