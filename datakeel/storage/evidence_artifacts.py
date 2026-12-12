# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Immutable JSON evidence, addressed by its bytes and referenced by a private digest."""

import hashlib
import json
import tempfile
from pathlib import Path
from typing import NamedTuple

from boto3.exceptions import Boto3Error
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import JsonValue, TypeAdapter

from datakeel.core.errors import DatakeelError, ValidationError
from datakeel.core.evidence_cache import KnowledgeBundle, KnowledgeBundleArtifact
from datakeel.core.models import AssetRef, LineageEvent
from datakeel.core.production_candidates import RevisionCandidates
from datakeel.core.vector_models import Digest
from datakeel.storage.objects import fresh_object, object_store

ARTIFACT_ERRORS = (OSError, ValueError, DatakeelError, BotoCoreError, Boto3Error, ClientError)
_MAX_CANDIDATE_BYTES = 8 * 1024 * 1024


class CandidateArtifact(NamedTuple):
    """A preallocated revision's verified snapshot and its immutable object reference."""

    snapshot: RevisionCandidates
    digest: str


def _key(namespace: str, digest: str) -> str:
    return f"{namespace}/{digest[:2]}/{digest}.json"


def _publish(namespace: str, content: bytes) -> str:
    digest = hashlib.sha256(content).hexdigest()
    with tempfile.TemporaryDirectory(prefix="datakeel-evidence-") as temporary:
        path = Path(temporary) / "bundle.json"
        path.write_bytes(content)
        object_store().put(path, _key(namespace, digest))
    return digest


def publish_candidates(snapshot: RevisionCandidates) -> CandidateArtifact:
    """Seal both geometry and revision identity before taking any database locks."""
    content = snapshot.model_dump_json().encode()
    if len(content) > _MAX_CANDIDATE_BYTES:
        message = "Candidate snapshot exceeds the storage limit"
        raise ValidationError(message)
    return CandidateArtifact(snapshot, _publish("candidates", content))


def load_candidates(reference: JsonValue) -> RevisionCandidates:
    """Read only a digest-addressed candidate object and verify it before parsing."""
    digest = TypeAdapter(Digest).validate_python(reference, strict=True)
    with (
        fresh_object(object_store(), _key("candidates", digest)) as path,
        path.open("rb") as stream,
    ):
        content = stream.read(_MAX_CANDIDATE_BYTES + 1)
    if len(content) > _MAX_CANDIDATE_BYTES or hashlib.sha256(content).hexdigest() != digest:
        message = "Invalid candidate snapshot bytes"
        raise ValidationError(message)
    return RevisionCandidates.model_validate_json(content)


def publish_bundle(event: LineageEvent, bundle: KnowledgeBundle) -> LineageEvent:
    """Publish an immutable artifact and put only its reference in the COMPLETE event."""
    content = json.dumps(bundle.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    revision = _publish("evidence", content.encode())
    artifact = KnowledgeBundleArtifact(
        object_key=_key("evidence", revision), content_revision=revision
    )
    return event.model_copy(
        update={
            "params": {
                **event.params,
                "run_id": bundle.run_id,
                "knowledge_bundle": artifact.model_dump(mode="json"),
            },
            "outputs": [ref for ref in event.outputs if ref.asset_type != "knowledge_bundle"]
            + [AssetRef(asset_type="knowledge_bundle", asset_id=revision, version="1.0")],
        }
    )


def load_bundle(event: LineageEvent) -> KnowledgeBundle:
    """Verify immutable artifact content before replaying any observation."""
    artifact = KnowledgeBundleArtifact.model_validate(event.params.get("knowledge_bundle"))
    content = object_store().materialize(artifact.object_key).read_bytes()
    if hashlib.sha256(content).hexdigest() != artifact.content_revision or not any(
        ref.asset_type == "knowledge_bundle" and ref.asset_id == artifact.content_revision
        for ref in event.outputs
    ):
        msg = "Knowledge bundle content hash or output reference does not match"
        raise ValidationError(msg)
    return KnowledgeBundle.model_validate_json(content)
