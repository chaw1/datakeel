# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Check scoped lexical seeds, bounded accepted paths and attributable RRF ranks."""

from itertools import permutations

import pytest
from pydantic import ValidationError

from datakeel.core.evidence_models import Assertion, AssertionStatus, EvidenceAnchor, ExtractorRef
from datakeel.core.kg_grounding_models import HybridSearchQuery
from datakeel.core.kg_queries import KGEntityView, KGQuery, KGQueryResult, KGRelationView
from datakeel.core.kg_registry import register_kg_schema
from datakeel.core.models import AssetRef
from datakeel.kg.hybrid_search import hybrid_search
from datakeel.kg.loader import get_schema
from datakeel.storage.database import Database
from datakeel.storage.evidence_rows import AssertionRow
from datakeel.storage.kg_queries import query_kg
from tests.kg.helpers import graph_product, seed_graph


@pytest.fixture(scope="module", autouse=True)
def _schema() -> None:
    register_kg_schema(get_schema())


def _anchor(source: str) -> EvidenceAnchor:
    ref = AssetRef(asset_type="file", asset_id=source, version="v1")
    return EvidenceAnchor(asset_ref=ref, content_revision="a" * 64)


def _entity(
    key: str, name: str, status: AssertionStatus = "accepted", source: str = "doc"
) -> KGEntityView:
    ref = AssetRef(asset_type="kg_entity", asset_id=key, version="v1")
    anchor = _anchor(source)
    mention = Assertion(
        id="mention-" + key,
        subject=ref,
        predicate="kg.mentions",
        object=anchor.asset_ref,
        status=status,
        anchors=(anchor,),
        extractor=ExtractorRef(id="fixture", version="1"),
        producer_event_id="event",
        run_id="run",
    )
    return KGEntityView(
        asset_ref=ref, name=name, type="system", mentions=(mention,), mention_count=1
    )


def _edge(
    key: str,
    head: KGEntityView,
    tail: KGEntityView,
    status: AssertionStatus = "accepted",
    sources: tuple[str, ...] = ("doc",),
    predicate: str = "kg.uses",
) -> KGRelationView:
    assertion = Assertion(
        id=key,
        subject=head.asset_ref,
        predicate=predicate,
        object=tail.asset_ref,
        status=status,
        anchors=tuple(_anchor(source) for source in sources),
        extractor=ExtractorRef(id="fixture", version="1"),
        producer_event_id="event",
        run_id="run",
    )
    return KGRelationView(
        assertion=assertion,
        head=head,
        tail=tail,
        extractor="fixture",
        model="demo",
        extraction_id="run",
    )


def _graph(entities: tuple[KGEntityView, ...], *edges: KGRelationView) -> KGQueryResult:
    return KGQueryResult(dataset_id="dataset", version_id="v1", entities=entities, relations=edges)


def test_accepted_one_hop_fuses_once_and_keeps_both_witnesses() -> None:
    """A partial lexical match also reached by the best seed outranks the exact match."""
    seed, other, only_graph, remote = (
        _entity("a", "Café"),
        _entity("b", "Café Lab"),
        _entity("c", "Widget"),
        _entity("d", "Far"),
    )
    edges = (
        _edge("z", seed, other),
        _edge("a", other, seed),
        _edge("b", only_graph, seed),
        _edge("second-hop", only_graph, remote),
    )
    graph = _graph((seed, other, only_graph, remote), *edges)
    query = HybridSearchQuery(text="  CAFE\u0301  ")
    first, second, third = hybrid_search(graph, query)
    assert (first.entity.name, second.entity.name, third.entity.name) == (
        "Café Lab",
        "Café",
        "Widget",
    )
    assert (first.lexical_rank, first.neighbor_rank) == (2, 1)
    assert first.score == pytest.approx(1 / 62 + 1 / 61)
    assert first.lexical_witness
    assert first.lexical_witness.assertion_id == "mention-b"
    assert first.neighbor_witness
    assert first.neighbor_witness.assertion_id == "a"
    assert (first.neighbor_witness.seed_id, first.neighbor_witness.predicate) == ("a", "kg.uses")
    assert first.neighbor_witness.status == "accepted"
    assert first.neighbor_witness.source == _anchor("doc").asset_ref
    assert (third.lexical_rank, third.neighbor_rank, third.lexical_witness) == (None, 2, None)
    assert third.score == pytest.approx(1 / 62)
    assert hybrid_search(_graph(tuple(reversed(graph.entities)), *reversed(edges)), query) == (
        first,
        second,
        third,
    )


def test_filter_all_three_parts_of_path_before_spending_neighbor_budget() -> None:
    """Sources and review status gate seed, edge and target before any cap is consumed."""
    seed, cross_seed = _entity("a", "Needle"), _entity("b", "Needle seed", source="other")
    nodes = (
        _entity("c", "Pending edge"),
        _entity("d", "Rejected edge"),
        _entity("e", "Wrong edge"),
        _entity("f", "Wrong endpoint source", source="other"),
        _entity("g", "Pending mention", "candidate"),
        _entity("h", "Disconnected"),
        _entity("i", "Goal"),
    )
    graph = _graph(
        (seed, cross_seed, *nodes),
        _edge("pending", seed, nodes[0], "candidate"),
        _edge("rejected", seed, nodes[1], "rejected"),
        _edge("other", seed, nodes[2], sources=("other",)),
        _edge("wrong-target", seed, nodes[3]),
        _edge("wrong-status", seed, nodes[4]),
        _edge("wrong-seed", cross_seed, nodes[5]),
        _edge("visible", seed, nodes[6], sources=("other", "doc")),
    )
    query = HybridSearchQuery(text="needle", source_id="doc", status="accepted", max_neighbors=1)
    seed_hit, only_neighbor = hybrid_search(graph, query)
    assert (seed_hit.entity.name, only_neighbor.entity.name) == ("Needle", "Goal")
    assert only_neighbor.neighbor_witness
    assert only_neighbor.neighbor_witness.source.asset_id == "doc"
    assert only_neighbor.neighbor_witness.assertion_id == "visible"
    assert "mentions" not in seed_hit.entity.model_dump()
    assert hybrid_search(graph, HybridSearchQuery(text="needle", source_id="missing")) == ()


@pytest.mark.parametrize("status", ["candidate", "rejected"])
def test_explicit_nonaccepted_status_only_returns_matching_lexical_mentions(
    status: AssertionStatus,
) -> None:
    """Requesting a human-review state cannot traverse an edge from a different state."""
    seed, accepted, neighbor = (
        _entity("a", "Same", status),
        _entity("b", "Same"),
        _entity("c", "Widget", status),
    )
    graph = _graph(
        (seed, accepted, neighbor),
        _edge("accepted", seed, neighbor),
        _edge("other", seed, neighbor, status),
    )
    (hit,) = hybrid_search(graph, HybridSearchQuery(text="Same", status=status))
    assert hit.entity.asset_ref == seed.asset_ref
    assert hit.lexical_witness
    assert hit.lexical_witness.status == status
    assert hit.neighbor_rank is None


def test_seed_final_and_global_unique_neighbor_caps_are_order_independent() -> None:
    """Limited lexical seeds drive expansion; repeated edges never consume extra target slots."""
    first, second, cutoff = _entity("a", "X"), _entity("b", "X"), _entity("c", "X")
    targets = (_entity("d", "After"), _entity("e", "Later"), _entity("f", "Last"))
    graph = _graph(
        (cutoff, second, first, *targets),
        _edge("discard", cutoff, second),
        _edge("last", first, targets[2]),
        _edge("later", first, targets[1]),
        _edge("earlier", first, targets[0]),
        _edge("dup", targets[0], first),
    )
    query = HybridSearchQuery(text="x", max_candidates=2, max_neighbors=1)
    expected = hybrid_search(graph, query)
    assert [hit.entity.asset_ref.asset_id for hit in expected] == ["a", "d"]
    assert expected[1].neighbor_witness
    assert expected[1].neighbor_witness.assertion_id == "dup"
    assert [
        hit.entity.asset_ref.asset_id
        for hit in hybrid_search(graph, query.model_copy(update={"max_neighbors": 0}))
    ] == ["a", "b"]
    for ordered in permutations(graph.relations):
        assert hybrid_search(graph.model_copy(update={"relations": ordered}), query) == expected


def test_full_name_prefix_substring_and_truncated_seed_order() -> None:
    """A lexical seed past the cap cannot introduce its differently worded neighbor."""
    exact = _entity("z", "Dock")
    prefix = _entity("y", "Docks")
    substring = _entity("a", "West Dock")
    outside = _entity("b", "Widget")
    graph = _graph((substring, prefix, exact, outside), _edge("outside", substring, outside))
    hits = hybrid_search(graph, HybridSearchQuery(text="dock", max_candidates=2))
    assert [hit.entity.asset_ref.asset_id for hit in hits] == ["z", "y"]
    assert all(hit.neighbor_rank is None for hit in hits)


def test_reviewed_kg_query_projection_can_be_ranked_directly(db: Database) -> None:
    """A local KG projection picks up the accepted edge between its two candidate mentions."""
    product, source = graph_product()
    assertions = seed_graph(db, product, source)
    relation = next(item for item in assertions if item.predicate == "kg.uses")
    with db.session() as session:
        row = session.get(AssertionRow, relation.id)
        assert row is not None
        row.status = "accepted"
        session.commit()
    graph = query_kg(
        db, KGQuery(dataset_id=source.dataset_id, version_id=source.dataset_version_id)
    )
    hits = hybrid_search(graph, HybridSearchQuery(text="Acme", source_id=source.file.asset_id))
    assert [hit.entity.name for hit in hits] == ["Acme", "Widget"]
    assert hits[1].neighbor_witness
    assert hits[1].neighbor_witness.assertion_id == relation.id


def test_blank_no_match_edge_only_and_multiversion_data_do_not_expose_nodes() -> None:
    """Only eligible projected entities with version-bound mentions and actual seeds can expand."""
    seed, neighbor, omitted = _entity("a", "X"), _entity("b", "Widget"), _entity("c", "Absent")
    old = neighbor.model_copy(
        update={"asset_ref": neighbor.asset_ref.model_copy(update={"version": "old"})}
    )
    no_mention = neighbor.model_copy(update={"mentions": (seed.mentions[0],)})
    graph = _graph(
        (seed, old, no_mention), _edge("stale", seed, old), _edge("omitted", seed, omitted)
    )
    assert hybrid_search(graph, HybridSearchQuery(text="no match")) == ()
    assert hybrid_search(graph, HybridSearchQuery(text="Widget")) == ()
    (hit,) = hybrid_search(graph, HybridSearchQuery(text="X"))
    assert hit.entity.asset_ref.asset_id == "a"


def test_rejected_alias_and_identical_normalized_names_preserve_independent_identities() -> None:
    """A rejected alias cannot provide a graph vote or collapse two homonyms."""
    left, right = _entity("a", "\uff21"), _entity("b", "A")
    alias = _edge("alias", left, right, status="rejected", predicate="kg.same_as")
    graph = _graph((right, left), alias)
    hits = hybrid_search(graph, HybridSearchQuery(text="a"))
    assert [hit.entity.asset_ref.asset_id for hit in hits] == ["a", "b"]
    assert all(hit.neighbor_witness is None for hit in hits)
    assert graph.relations[0].assertion.status == "rejected"
    with pytest.raises(ValidationError, match="frozen"):
        hits[0].score = 1


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("max_candidates", 0),
        ("max_candidates", 501),
        ("max_neighbors", -1),
        ("max_neighbors", 501),
        ("max_neighbors", True),
        ("text", " \n"),
        ("source_id", " "),
    ],
)
def test_request_rejects_bad_caps_and_empty_filters(field: str, bad: object) -> None:
    """The frozen boundary requires meaningful text and integer budgets within its hard ceiling."""
    with pytest.raises(ValidationError):
        HybridSearchQuery.model_validate({"text": "x", field: bad})
