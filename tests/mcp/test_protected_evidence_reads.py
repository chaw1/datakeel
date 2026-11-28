# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Check authorization of related sources and measure interleaved token verification."""

from __future__ import annotations

import asyncio
from collections import Counter
from statistics import median
from time import perf_counter_ns
from typing import TYPE_CHECKING

from rich.console import Console

from datakeel.core.evidence_cache import KnowledgeBundle
from datakeel.core.evidence_models import Assertion, EvidenceAnchor, ExtractorRef
from datakeel.core.models import AssetRef, LineageEvent
from datakeel.mcp.evidence_uri import evidence_uri
from datakeel.mcp.protected_auth import EvidenceTokenVerifier
from datakeel.storage.evidence_store import record_extraction
from datakeel.storage.tool_invocations import list_invocations
from tests.assets.entry_helpers import revoke
from tests.mcp.test_protected_evidence_auth import IssuerFixture
from tests.mcp.test_protected_evidence_protocol import (
    FIND,
    authorized_read,
    discover,
    listener,
    protect_sample,
    protocol_client,
    seed_sample,
)

if TYPE_CHECKING:
    import pytest
    from fastmcp.server.auth import AccessToken

    from datakeel.storage.database import Database


def _add_peer(db: Database, primary: AssetRef, peer: AssetRef) -> None:
    inputs = [
        AssetRef(asset_type="file", asset_id="primary-image", version=primary.version),
        AssetRef(asset_type="file", asset_id="peer-image", version=peer.version),
    ]
    event = LineageEvent(
        idempotency_key="protected-evidence-pair",
        event_type="COMPLETE",
        operator="evidence.phash_pair",
        inputs=inputs,
        outputs=[AssetRef(asset_type="knowledge_bundle", asset_id="protected-peer-bundle")],
        params={"run_id": "protected-peer"},
    )
    assertion = Assertion(
        subject=inputs[1],
        object=inputs[0],
        predicate="near_duplicate_of",
        distance=1,
        anchors=tuple(EvidenceAnchor(asset_ref=ref, content_revision="a" * 64) for ref in inputs),
        extractor=ExtractorRef(id=event.operator, version="1"),
        producer_event_id=event.event_id,
        run_id="protected-peer",
    )
    record_extraction(db, event, KnowledgeBundle(run_id="protected-peer", assertions=(assertion,)))


def test_unrestricted_primary_still_checks_operator_grant_for_related_source(
    db: Database, offline_network: None
) -> None:
    """A readable primary cannot carry unauthorized near-duplicate evidence across datasets."""
    issuer = IssuerFixture(db)
    primary, peer = seed_sample(db), seed_sample(db, "peer")
    assert primary.version
    uri = evidence_uri(primary.asset_id, primary.version, "primary-image")
    peer_grant = protect_sample(db, peer)
    _add_peer(db, primary, peer)

    async def scenario() -> None:
        async with (
            listener(db, issuer) as url,
            protocol_client(url, issuer.token()) as reader,
            protocol_client(url, issuer.token("subject-b")) as other,
        ):
            assert await discover(reader, primary.asset_id) == uri
            assert await authorized_read(reader, uri)
            assert not await authorized_read(other, uri)
            denied = await other.call_tool_mcp(FIND, {"dataset_id": primary.asset_id})
            assert denied.is_error
            async with (
                listener(db, issuer, primary.asset_id) as bound_url,
                protocol_client(bound_url, issuer.token()) as bound,
            ):
                assert not await authorized_read(bound, uri)
                assert (await bound.call_tool_mcp(FIND, {})).is_error
            revoke(db, peer_grant)
            assert not await authorized_read(reader, uri)
            denied = await reader.call_tool_mcp(FIND, {"dataset_id": primary.asset_id})
            assert denied.is_error

    asyncio.run(scenario())


def test_1000_mixed_subject_reads_time_each_verification_and_match_audit(
    db: Database, monkeypatch: pytest.MonkeyPatch, offline_network: None
) -> None:
    """Overlap groups of ten loopback requests and time the uncached server verification step."""
    issuer = IssuerFixture(db)
    source = seed_sample(db)
    protect_sample(db, source)
    elapsed_us: list[float] = []
    verify = EvidenceTokenVerifier.verify_token

    async def timed(verifier: EvidenceTokenVerifier, token: str) -> AccessToken | None:
        start = perf_counter_ns()
        result = await verify(verifier, token)
        elapsed_us.append((perf_counter_ns() - start) / 1000)
        return result

    async def scenario() -> tuple[int, int]:
        async with (
            listener(db, issuer) as url,
            protocol_client(url, issuer.token()) as reader,
            protocol_client(url, issuer.token("subject-b", kid="key2")) as other,
        ):
            uri = await discover(reader, source.asset_id)
            monkeypatch.setattr(EvidenceTokenVerifier, "verify_token", timed)
            mixups = denials = 0
            expected = [True, False] * 5
            for _ in range(100):
                actual = await asyncio.gather(
                    *(authorized_read(reader if allowed else other, uri) for allowed in expected)
                )
                mixups += sum(a != e for a, e in zip(actual, expected, strict=True))
                denials += actual.count(False)
            monkeypatch.setattr(EvidenceTokenVerifier, "verify_token", verify)
            return mixups, denials

    mixups, denials = asyncio.run(scenario())
    counts = Counter(
        (r.actor, r.status) for r in list_invocations(db) if r.name == "resources/read"
    )
    assert counts == {("operator-a", "SUCCEEDED"): 500, ("operator-b", "FAILED"): 500}
    assert (mixups, denials, len(elapsed_us)) == (0, 500, 1000)
    p50, p95 = median(elapsed_us), sorted(elapsed_us)[949]
    Console().print(
        f"1000 reads, {denials} denied, {mixups} actor mismatches, 0 external calls; "
        f"per-request verification P50 {p50:.1f} us, P95 {p95:.1f} us.",
        soft_wrap=True,
    )
