# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Fuse lexical entity matches with their accepted, one-hop graph neighbors."""

from bisect import insort
from collections.abc import Iterable, Iterator
from heapq import nsmallest

from datakeel.core.evidence_models import Assertion
from datakeel.core.kg_grounding_models import (
    HybridSearchHit,
    HybridSearchQuery,
    NeighborWitness,
    SearchWitness,
)
from datakeel.core.kg_product import KGEntity
from datakeel.core.kg_queries import KGQueryResult
from datakeel.core.models import AssetRef
from datakeel.kg.text import normalize_name

_RRF_K = 60
type _RefKey = tuple[str, str, str, str | None]
type _PathKey = tuple[int, str, str]
type _Path = tuple[_PathKey, KGEntity, NeighborWitness]
type _Node = tuple[KGEntity, SearchWitness]


def _key(ref: AssetRef) -> _RefKey:
    return ref.namespace, ref.asset_type, ref.asset_id, ref.version


def _witness(assertions: Iterable[Assertion], query: HybridSearchQuery) -> SearchWitness | None:
    choices = (
        (item.id, anchor.asset_ref.model_dump_json(), item, anchor.asset_ref)
        for item in assertions
        if query.status is None or item.status == query.status
        for anchor in item.anchors
        if query.source_id is None or anchor.asset_ref.asset_id == query.source_id
    )
    choice = min(choices, key=lambda entry: entry[:2], default=None)
    if choice is None:
        return None
    return SearchWitness(assertion_id=choice[0], status=choice[2].status, source=choice[3])


def _eligible(graph: KGQueryResult, query: HybridSearchQuery) -> Iterator[tuple[_RefKey, _Node]]:
    for view in graph.entities:
        key = _key(view.asset_ref)
        mentions = (
            m for m in view.mentions if m.predicate == "kg.mentions" and _key(m.subject) == key
        )
        if view.asset_ref.version == graph.version_id and (witness := _witness(mentions, query)):
            entity = KGEntity(asset_ref=view.asset_ref, name=view.name, type=view.type)
            yield key, (entity, witness)


def _lexical(nodes: Iterable[_Node], text: str) -> Iterator[tuple[tuple[bool, bool, str], _Node]]:
    needle = normalize_name(text)
    for node in nodes:
        entity, _ = node
        name = normalize_name(entity.name)
        if needle in name:
            yield (name != needle, not name.startswith(needle), entity.asset_ref.asset_id), node


def _paths(
    graph: KGQueryResult,
    seeds: dict[_RefKey, int],
    targets: dict[_RefKey, _Node],
    query: HybridSearchQuery,
) -> Iterator[_Path]:
    if not seeds or not query.max_neighbors or query.status not in (None, "accepted"):
        return
    for relation in graph.relations:
        edge = relation.assertion
        if edge.status != "accepted" or not isinstance(edge.object, AssetRef):
            continue
        for seed, target in ((edge.subject, edge.object), (edge.object, edge.subject)):
            first, second = _key(seed), _key(target)
            if first == second or first not in seeds or second not in targets:
                continue
            if witness := _witness((edge,), query):
                path = NeighborWitness(
                    **witness.model_dump(), seed_id=seed.asset_id, predicate=edge.predicate
                )
                yield (seeds[first], target.asset_id, edge.id), targets[second][0], path


def _neighbors(paths: Iterable[_Path], limit: int) -> list[_Path]:
    best: dict[str, _Path] = {}
    ordered: list[_PathKey] = []
    for path in paths:
        priority, entity, _ = path
        target_id = entity.asset_ref.asset_id
        if len(ordered) == limit and priority >= ordered[-1]:
            continue
        if previous := best.get(target_id):
            if previous[0] <= priority:
                continue
            ordered.remove(previous[0])
        elif len(ordered) == limit:
            del best[ordered.pop()[1]]
        best[target_id] = path
        insort(ordered, priority)
    return [best[target] for _, target, _ in ordered]


def hybrid_search(graph: KGQueryResult, query: HybridSearchQuery) -> tuple[HybridSearchHit, ...]:
    """Rank one authorized graph projection with one reciprocal vote per channel."""
    seeds: dict[_RefKey, int] = {}
    hits: dict[str, HybridSearchHit] = {}
    nodes = dict(_eligible(graph, query))
    lexical = nsmallest(
        query.max_candidates, _lexical(nodes.values(), query.text), key=lambda item: item[0]
    )
    for rank, (_, (entity, witness)) in enumerate(lexical, 1):
        key = entity.asset_ref.asset_id
        seeds[_key(entity.asset_ref)] = rank
        hits[key] = HybridSearchHit(
            entity=entity, lexical_rank=rank, lexical_witness=witness, score=1 / (_RRF_K + rank)
        )
    neighbors = _neighbors(_paths(graph, seeds, nodes, query), query.max_neighbors)
    for rank, (_, entity, path) in enumerate(neighbors, 1):
        key = entity.asset_ref.asset_id
        previous = hits.get(key)
        hits[key] = HybridSearchHit(
            entity=entity,
            neighbor_witness=path,
            neighbor_rank=rank,
            lexical_rank=previous.lexical_rank if previous else None,
            lexical_witness=previous.lexical_witness if previous else None,
            score=(previous.score if previous else 0) + 1 / (_RRF_K + rank),
        )
    order = sorted(
        hits.values(),
        key=lambda h: (-h.score, h.lexical_rank or float("inf"), h.entity.asset_ref.asset_id),
    )
    return tuple(order[: query.max_candidates])
