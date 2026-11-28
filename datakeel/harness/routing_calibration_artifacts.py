# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exchange calibrated tables in the JSON profile of YAML 1.2 using the standard library."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC
from typing import TYPE_CHECKING

from datakeel.core.routing_calibration_models import ArtifactEnvelope

if TYPE_CHECKING:
    from datetime import datetime

    from datakeel.core.routing_calibration_models import CalibrationArtifact


def is_current(expires_at: datetime, as_of: datetime) -> bool:
    """Treat the expiry instant as stale and require an explicit timezone for the replay."""
    return as_of.utcoffset() is not None and as_of.astimezone(UTC) < expires_at.astimezone(UTC)


def artifact_digest(artifact: CalibrationArtifact) -> str:
    """Hash canonical UTF-8 JSON of the typed payload, independent of envelope layout."""
    canonical = json.dumps(
        artifact.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def dump_artifact(artifact: CalibrationArtifact) -> str:
    """Emit a versioned YAML 1.2 document with exact decimal strings and no nonfinite numbers."""
    envelope = ArtifactEnvelope(version=1, payload=artifact, sha256=artifact_digest(artifact))
    return envelope.model_dump_json(indent=2) + "\n"


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        msg = "Duplicate artifact field"
        raise ValueError(msg)
    return fields


def load_artifact(document: str, *, expected_digest: str | None = None) -> CalibrationArtifact:
    """Validate schema and checksum and optionally match an independently pinned digest."""
    envelope = ArtifactEnvelope.model_validate(
        json.loads(document, object_pairs_hook=_unique_fields)
    )
    actual = artifact_digest(envelope.payload)
    if actual != envelope.sha256 or (expected_digest is not None and actual != expected_digest):
        msg = "Calibration artifact SHA-256 mismatch"
        raise ValueError(msg)
    return envelope.payload
