# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Project direct observations into bounded curation batches and audit retained captions."""

import unicodedata
from collections import defaultdict
from collections.abc import Iterable

from datakeel.core.review_batch_models import (
    CaptionFinding,
    CaptionRecord,
    CaptionStatus,
    CaptionVerdict,
    RetainedCaptionReport,
    RetainedCaptionRequest,
    ReviewBatch,
    ReviewBatchComparison,
    ReviewBatchProjection,
    SimilarityEdge,
    SkippedBridgeEdge,
)


class _Components:
    def __init__(self, asset_ids: tuple[str, ...]) -> None:
        self._parents = {asset_id: asset_id for asset_id in asset_ids}
        self.sizes = dict.fromkeys(asset_ids, 1)

    def root(self, asset_id: str) -> str:
        while self._parents[asset_id] != asset_id:
            self._parents[asset_id] = self._parents[self._parents[asset_id]]
            asset_id = self._parents[asset_id]
        return asset_id

    def join(self, left_root: str, right_root: str) -> None:
        if self.sizes[left_root] < self.sizes[right_root]:
            left_root, right_root = right_root, left_root
        self._parents[right_root] = left_root
        self.sizes[left_root] += self.sizes.pop(right_root)

    def members(self) -> dict[str, list[str]]:
        # Parents keep their original sorted insertion order, including after path compression.
        groups: dict[str, list[str]] = defaultdict(list)
        for asset_id in self._parents:
            groups[self.root(asset_id)].append(asset_id)
        return groups


def _prepare(
    edges: Iterable[SimilarityEdge], max_cluster_size: int, asset_ids: Iterable[object]
) -> tuple[list[SimilarityEdge], tuple[str, ...]]:
    if type(max_cluster_size) is not int or max_cluster_size < 1:
        message = "max_cluster_size must be a positive integer"
        raise ValueError(message)
    if isinstance(asset_ids, (str, bytes)):
        message = "Pass asset IDs as a collection, including for a single isolated asset"
        raise TypeError(message)
    ids: set[str] = set()
    for asset_id in asset_ids:
        if not isinstance(asset_id, str) or not asset_id.strip():
            message = "Asset IDs must be nonblank strings"
            raise ValueError(message)
        ids.add(asset_id)
    ordered = sorted(edges, key=lambda e: (-e.score, e.source_id, e.target_id, e.kind))
    for edge in ordered:
        ids.update((edge.source_id, edge.target_id))
    return ordered, tuple(sorted(ids))


def _project(
    edges: list[SimilarityEdge], asset_ids: tuple[str, ...], max_cluster_size: int
) -> ReviewBatchProjection:
    components = _Components(asset_ids)
    within: list[SimilarityEdge] = []
    skipped: list[SkippedBridgeEdge] = []
    for edge in edges:
        left, right = components.root(edge.source_id), components.root(edge.target_id)
        if left != right:
            left_size, right_size = components.sizes[left], components.sizes[right]
            if left_size + right_size > max_cluster_size:
                skipped.append(
                    SkippedBridgeEdge(edge=edge, source_size=left_size, target_size=right_size)
                )
                continue
            components.join(left, right)
        within.append(edge)

    # A rejected union stays over the cap as both components grow.
    # Accepted and already-internal observations belong to exactly one final batch.
    observations: dict[str, list[SimilarityEdge]] = defaultdict(list)
    for edge in within:
        observations[components.root(edge.source_id)].append(edge)
    batches = tuple(
        ReviewBatch(asset_ids=tuple(members), observed_edges=tuple(observations[root]))
        for root, members in components.members().items()
    )
    return ReviewBatchProjection(
        max_cluster_size=max_cluster_size, batches=batches, skipped_bridges=tuple(skipped)
    )


def build_review_batches(
    edges: Iterable[SimilarityEdge], max_cluster_size: int = 8, *, asset_ids: Iterable[str] = ()
) -> ReviewBatchProjection:
    """Group observations for curation, auditing every edge cut by the review cap."""
    ordered, nodes = _prepare(edges, max_cluster_size, asset_ids)
    return _project(ordered, nodes, max_cluster_size)


def compare_review_batches(
    edges: Iterable[SimilarityEdge], max_cluster_size: int = 8, *, asset_ids: Iterable[str] = ()
) -> ReviewBatchComparison:
    """Compare bounded batches with uncapped connectivity over all supplied observations."""
    ordered, nodes = _prepare(edges, max_cluster_size, asset_ids)
    complete = _Components(nodes)
    for edge in ordered:
        left, right = complete.root(edge.source_id), complete.root(edge.target_id)
        if left != right:
            complete.join(left, right)
    return ReviewBatchComparison(
        projection=_project(ordered, nodes, max_cluster_size),
        complete_exclusion_components=tuple(tuple(group) for group in complete.members().values()),
    )


def _caption_text(caption: str) -> str:
    return " ".join(unicodedata.normalize("NFC", caption).split())


def _pixel_witnesses(
    retained: tuple[CaptionRecord, ...],
) -> dict[tuple[str, str | None], list[str]]:
    # A missing text key indexes any caption on these pixels, for a captionless removal.
    witnesses: dict[tuple[str, str | None], list[str]] = defaultdict(list)
    for record in sorted(retained, key=lambda r: r.asset_id):
        if record.pixel_sha256 is not None:
            witnesses[record.pixel_sha256, None].append(record.asset_id)
            witnesses[record.pixel_sha256, _caption_text(record.caption)].append(record.asset_id)
    return witnesses


_STATUS_ORDER: tuple[CaptionStatus, ...] = ("redundant", "complementary", "mismatch", "unresolved")


def _caption_finding(
    removed: CaptionRecord,
    verdicts: dict[str, CaptionVerdict],
    witnesses: dict[tuple[str, str | None], list[str]],
) -> CaptionFinding:
    best = min(
        verdicts.values(),
        key=lambda v: (_STATUS_ORDER.index(v.status), v.retained.asset_id),
        default=None,
    )
    if (best is None or best.status != "redundant") and removed.pixel_sha256 is not None:
        text = _caption_text(removed.caption)
        for kept_id in witnesses.get((removed.pixel_sha256, text or None), ()):
            if kept_id not in verdicts:
                return CaptionFinding(
                    removed=removed,
                    status="redundant",
                    retained_id=kept_id,
                    basis="identical_pixels_and_caption" if text else "empty_caption",
                )
    if best is not None:
        return CaptionFinding(
            removed=removed,
            status=best.status,
            retained_id=best.retained.asset_id,
            basis=best.source,
        )
    return CaptionFinding(
        removed=removed, status="unresolved", retained_id=None, basis="no_witness"
    )


def evaluate_retained_captions(request: RetainedCaptionRequest) -> RetainedCaptionReport:
    """Find a surviving witness for each proposed removal using exact pixels or a direct verdict."""
    # A copied proposal may have changed its retained set without revalidating verdicts.
    request = RetainedCaptionRequest.model_validate(request)
    witnesses = _pixel_witnesses(request.retained)
    by_removed: dict[str, dict[str, CaptionVerdict]] = defaultdict(dict)
    for verdict in request.verdicts:
        by_removed[verdict.removed.asset_id][verdict.retained.asset_id] = verdict
    return RetainedCaptionReport(
        findings=tuple(
            _caption_finding(removed, by_removed[removed.asset_id], witnesses)
            for removed in sorted(request.removed, key=lambda r: r.asset_id)
        )
    )
