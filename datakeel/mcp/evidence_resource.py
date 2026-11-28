# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Resolve a discovered evidence identity against current policy and its source manifest."""

import logging
from collections.abc import Callable, Iterable
from typing import Literal

from fastmcp import FastMCP
from fastmcp.exceptions import ResourceError

from datakeel.core.data_asset_models import AccessContext
from datakeel.core.errors import AuthorizationError, NotFoundError
from datakeel.core.models import AssetRef, BoundaryModel, FileItem, JsonDocument
from datakeel.dataset_store.version_stream import require_version, stream_manifest
from datakeel.evidence.query_models import EvidenceSample
from datakeel.mcp.evidence_uri import EVIDENCE_URI_TEMPLATE, EvidenceResourceTemplate
from datakeel.mcp.options import GatewayOptions
from datakeel.storage.data_asset_access import require_access
from datakeel.storage.database import Database
from datakeel.storage.evidence_import import source_manifest
from datakeel.storage.evidence_queries import get_evidence, sample_refs

type Split = Literal["train", "val", "test"]


class EvidenceManifest(BoundaryModel):
    """Retain paired sample splits and the identities of files and attached sidecars."""

    source_version: str
    splits: dict[str, Split | None]
    file_ids: frozenset[str]


def _index_files(version: str, files: Iterable[FileItem]) -> EvidenceManifest:
    splits: dict[str, Split | None] = {}
    identities: set[str] = set()
    for file in files:
        identities.add(file.id)
        metadata = JsonDocument.model_validate(file.metadata).root
        paired = metadata.get("evidence_sample")
        if not isinstance(paired, dict) or paired.get("sample_key") is None:
            continue
        split = metadata.get("split", paired.get("split"))
        splits[file.id] = split if split in ("train", "val", "test") else None
        for key in ("caption", "annotation"):
            sidecar = paired.get(key)
            if isinstance(sidecar, dict) and isinstance(sidecar_id := sidecar.get("id"), str):
                identities.add(sidecar_id)
    return EvidenceManifest(source_version=version, splits=splits, file_ids=frozenset(identities))


def evidence_manifest(db: Database, dataset_id: str) -> EvidenceManifest:
    """Index the dataset's original immutable manifest without opening any file."""
    version, files = source_manifest(db, dataset_id)
    return _index_files(version, files)


def evidence_detail_refs(sample: EvidenceSample) -> tuple[AssetRef, ...]:
    """Include all genuine sources and any additional verification locations."""
    locations = (
        location.source
        for assertion in sample.assertions
        if assertion.verification_detail
        for location in assertion.verification_detail.locations
    )
    return tuple(dict.fromkeys((*sample_refs(sample), *locations)))


def source_version_refs(refs: tuple[AssetRef, ...]) -> tuple[AssetRef, ...]:
    """Authorize version ownership even for nested sidecars absent from top-level file IDs."""
    versions = dict.fromkeys(ref.version for ref in refs if ref.version is not None)
    return tuple(AssetRef(asset_type="version", asset_id=v, version=v) for v in versions)


def check_related_scope(
    db: Database, dataset_id: str, source: EvidenceManifest, refs: tuple[AssetRef, ...]
) -> None:
    """Require every disclosed source, including sidecars and vector peers, to belong here."""
    msg = "Evidence source is outside the gateway dataset scope"
    versions = {source.source_version: source.file_ids}
    with db.session() as session:
        for ref in refs:
            if (
                ref.asset_type not in {"file", "artifact"}
                or ref.namespace != "default"
                or not ref.version
            ):
                raise AuthorizationError(msg)
            if ref.version not in versions:
                try:
                    require_version(session, dataset_id, ref.version)
                except NotFoundError as error:
                    raise AuthorizationError(msg) from error
                versions[ref.version] = _index_files(
                    ref.version, stream_manifest(session, ref.version)
                ).file_ids
            if ref.asset_id not in versions[ref.version]:
                raise AuthorizationError(msg)


def _evidence_detail(
    db: Database,
    options: GatewayOptions,
    dataset_id: str,
    source_version: str,
    asset_id: str,
    external_actor: Callable[[], str] | None,
) -> EvidenceSample:
    if not options.allows("find_evidence_refs") or (
        options.dataset_id is not None and options.dataset_id != dataset_id
    ):
        msg = "Evidence resource is outside the gateway scope"
        raise AuthorizationError(msg)
    actor = external_actor() if external_actor is not None else "local"
    access = AccessContext(actor=actor, entry="mcp", scope="query")
    requested = (
        AssetRef(asset_id=dataset_id, version=source_version),
        AssetRef(asset_type="file", asset_id=asset_id, version=source_version),
    )
    with db.session() as session:
        require_version(session, dataset_id, source_version)
    require_access(db, requested, access, record=False)
    source = evidence_manifest(db, dataset_id)
    if source.source_version != source_version or asset_id not in source.splits:
        msg = "Evidence sample not found in the original dataset version"
        raise NotFoundError(msg)
    sample = get_evidence(db, asset_id, version_id=source_version, access=access)
    if (
        sample.dataset_id != dataset_id
        or sample.source_version != source_version
        or sample.asset_ref.version != source_version
        or sample.asset_ref.asset_id != asset_id
    ):
        msg = "Evidence sample does not match its pinned identity"
        raise AuthorizationError(msg)
    refs = evidence_detail_refs(sample)
    if options.dataset_id is not None:
        check_related_scope(db, dataset_id, source, refs)
    # A reference-only cluster is authorized as an output, but its source scope comes
    # from the member files in its typed measurement, not its synthetic version hash.
    outputs = tuple(a.object for a in sample.assertions if isinstance(a.object, AssetRef))
    require_access(
        db,
        (*requested, *refs, *outputs, *source_version_refs(refs)),
        access,
        record=external_actor is not None,
    )
    return sample.model_copy(update={"split": source.splits[asset_id]})


def register_evidence_resource(
    server: FastMCP,
    db: Database,
    options: GatewayOptions,
    *,
    external_actor: Callable[[], str] | None = None,
) -> None:
    """Publish the resource template under the same server policy as discovery."""
    if not options.allows("find_evidence_refs"):
        return

    def evidence_detail(dataset_id: str, source_version: str, asset_id: str) -> str:
        """Read one paired sample and its authorized evidence at the referenced version."""
        try:
            return _evidence_detail(
                db, options, dataset_id, source_version, asset_id, external_actor
            ).model_dump_json()
        except Exception as error:
            # Domain and validation errors may include the protected row or its storage location.
            msg = "Evidence resource unavailable"
            if external_actor is not None:
                # The durable protected audit already records this refusal.
                raise ResourceError(msg, log_level=logging.DEBUG) from None
            raise ResourceError(msg) from error

    server.add_template(
        EvidenceResourceTemplate.from_function(
            evidence_detail, EVIDENCE_URI_TEMPLATE, mime_type="application/json"
        )
    )
