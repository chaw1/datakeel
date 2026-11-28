# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Bind displayed quotations to independently computed source fingerprints and positions."""

import hashlib
import unicodedata
from itertools import combinations

import pytest
from pydantic import ValidationError as ModelError

from datakeel.core.errors import ValidationError
from datakeel.core.evidence_models import Assertion, EvidenceAnchor, ExtractorRef, TextSpan
from datakeel.core.kg_contracts import ExtractedRelation
from datakeel.core.kg_grounding_models import SourceSpanSelector
from datakeel.core.kg_queries import KGEntityView, KGQueryResult
from datakeel.core.kg_registry import register_kg_schema
from datakeel.core.models import AssetRef
from datakeel.kg.loader import get_schema
from datakeel.kg.span_render import render_span
from datakeel.storage.kg_graph import project_graph


def _selector(
    text: str, start: int = 0, end: int | None = None, source_id: str = "document"
) -> SourceSpanSelector:
    nfc = unicodedata.normalize("NFC", text)
    return SourceSpanSelector(
        source_id=source_id,
        raw_bytes_sha256=hashlib.sha256(text.encode()).hexdigest(),
        nfc_text_sha256=hashlib.sha256(nfc.encode()).hexdigest(),
        start=start,
        end=len(nfc) if end is None else end,
    )


def test_combining_marks_and_repeated_phrases_bind_the_second_occurrence() -> None:
    """A supplementary character counts as one code point and NFC composes the accent."""
    text = "🙂 Cafe\u0301 • Cafe\u0301!"
    selector = _selector(text, 9, 13)
    rendered = render_span("document", text.encode(), selector, reported_quote="Cafe\u0301")
    assert selector.raw_bytes_sha256 != selector.nfc_text_sha256
    assert rendered.selector == selector
    assert rendered.quote == "Café"
    assert rendered.support == "normalized"
    assert rendered.review_hints == ()


@pytest.mark.parametrize(
    ("reported", "support"),
    [
        (None, "verbatim"),
        ("Straße \uff21", "verbatim"),
        ("STRASSEa", "normalized"),
        ("Straße B", "candidate_only"),
        ("", "candidate_only"),
        ("   ", "candidate_only"),
    ],
)
def test_reported_quote_only_classifies_the_rendered_slice(
    reported: str | None, support: str
) -> None:
    """Neither a fabrication nor a compatibility rewrite can enter display text."""
    text = "Before Straße \uff21 after"
    result = render_span("document", text.encode(), _selector(text, 7, 15), reported_quote=reported)
    assert (result.quote, result.support) == ("Straße \uff21", support)
    assert "reported_quote" not in result.model_dump()


def test_matching_part_of_a_casefold_expansion_has_only_candidate_support() -> None:
    """One s cannot identify a whole sharp s by normalized match."""
    result = render_span("document", "ß".encode(), _selector("ß"), reported_quote="s")
    assert (result.quote, result.support) == ("ß", "candidate_only")


def test_revised_bytes_fail_even_when_the_entire_nfc_document_is_identical() -> None:
    """An NFC-equivalent revision still has a different original-byte fingerprint."""
    with pytest.raises(ValidationError, match="byte revision"):
        render_span("document", "Café".encode(), _selector("Cafe\u0301"))


def test_source_identity_and_coordinate_hash_are_independently_checked() -> None:
    """Text position alone cannot rebind a selection to a copy or another normalization."""
    selector = _selector("正文")
    with pytest.raises(ValidationError, match="identity"):
        render_span("copy", "正文".encode(), selector)
    wrong_nfc = selector.model_copy(update={"nfc_text_sha256": "0" * 64})
    with pytest.raises(ValidationError, match="NFC text revision"):
        render_span("document", "正文".encode(), wrong_nfc)


def test_invalid_utf8_cannot_be_rendered_as_replacement_characters() -> None:
    """Even a matching byte digest cannot manufacture offsets in a binary file."""
    invalid = b"\xff"
    selector = _selector("A").model_copy(
        update={"raw_bytes_sha256": hashlib.sha256(invalid).hexdigest()}
    )
    with pytest.raises(UnicodeDecodeError):
        render_span("document", invalid, selector)


@pytest.mark.parametrize(
    ("start", "end"), [(-1, 2), (0, 0), (1, 1), (2, 1), (True, 2), ("0", 1), (0, 1.25)]
)
def test_selector_coordinate_shape_is_strict(start: object, end: object) -> None:
    """Wire offsets must be increasing nonnegative integers."""
    values = {**_selector("abc").model_dump(), "start": start, "end": end}
    with pytest.raises(ModelError):
        SourceSpanSelector.model_validate(values)


def test_selector_and_result_are_frozen_and_selector_rejects_injected_text() -> None:
    """The coordinate-only contract rejects an extra quote from the model."""
    selector = _selector("Title")
    with pytest.raises(ModelError, match="extra_forbidden"):
        SourceSpanSelector.model_validate({**selector.model_dump(), "quote": "Invented"})
    result = render_span("document", b"Title", selector)
    with pytest.raises(ModelError, match="frozen"):
        result.quote = "Edited"
    with pytest.raises(ModelError, match="frozen"):
        selector.start = 1


@pytest.mark.parametrize(("start", "end"), [(0, 4), (2, 5), (5, 12)])
def test_repeated_text_outside_the_block_is_never_used_as_a_fallback(start: int, end: int) -> None:
    """Both interval ends and block containment are checked before Python slicing."""
    selector = _selector("same same", start, end)
    with pytest.raises(ValidationError, match="outside"):
        render_span("document", b"same same", selector, block=TextSpan(start=5, end=9))
    assert render_span("document", b"same same", _selector("same same", 5, 9)).quote == "same"


def test_transcript_offsets_and_revisions_belong_to_the_transcript_asset() -> None:
    """Text evidence addresses the UTF-8 transcript even when it describes an image."""
    text, transcript_id = "第一行\n第二行", "image-transcript-v1"
    selector = _selector(text, 4, 7, transcript_id)
    result = render_span(transcript_id, text.encode(), selector, block=TextSpan(start=4, end=7))
    assert (result.selector.source_id, result.quote) == (transcript_id, "第二行")
    with pytest.raises(ValidationError, match="identity"):
        render_span("original-image", text.encode(), selector)
    with pytest.raises(ValidationError, match="byte revision"):
        render_span(transcript_id, b"image bytes", selector)


@pytest.mark.parametrize(
    ("text", "head", "tail", "predicate", "expected"),
    [
        ("Alpha uses Beta.", "Alpha", "Beta", "uses", ()),
        ("STRASSE uses Bob.", "Straße", "Bob", "uses", ()),
        ("Alpha does not use Beta.", "Alpha", "Beta", "uses", ("local_negation",)),
        ("Alpha is not located in Beta.", "Alpha", "Beta", "located_in", ("local_negation",)),
        ("Alpha does not work for Beta.", "Alpha", "Beta", "works_for", ("local_negation",)),
        ("Beta works for Alpha.", "Alpha", "Beta", "works_for", ("roles_reversed",)),
        ("Beta uses Alpha.", "Alpha", "Beta", "uses", ("roles_reversed",)),
        (
            "Beta no longer owns Alpha.",
            "Alpha",
            "Beta",
            "owns",
            ("local_negation", "roles_reversed"),
        ),
        ("Alpha did not use Gamma. Beta left.", "Alpha", "Beta", "uses", ()),
        ("Beta was hired by Alpha.", "Alpha", "Beta", "hired", ()),
        ("Beta referred to Alpha.", "Alpha", "Beta", "owns", ()),
        ("Beta uses Alpha; Alpha uses Beta.", "Alpha", "Beta", "uses", ()),
        ("Alphaville uses Beta.", "Alpha", "Beta", "uses", ("head_missing",)),
        ("B does not use Café.", "B", "Caf", "uses", ("tail_missing",)),
        ("ÉAnn uses Iris.", "Ann", "Iris", "uses", ("head_missing",)),
        ("甲组使用Widget。", "Widget", "甲组", "uses", ("roles_reversed",)),
        ("甲组不 使用Widget。", "甲组", "Widget", "uses", ("local_negation",)),
        ("Alpha owns this.", "Alpha", "Beta", "owns", ("tail_missing",)),
        ("Neither endpoint.", "Alpha", "Beta", "owns", ("head_missing", "tail_missing")),
        ("甲组并未使用乙平台。", "甲组", "乙平台", "uses", ("local_negation",)),
    ],
)
def test_relation_review_requires_a_local_literal_cue(
    text: str, head: str, tail: str, predicate: str, expected: tuple[str, ...]
) -> None:
    """Presence, negation and directed role checks have no bearing on quote fidelity."""
    claim = ExtractedRelation(head=head, tail=tail, relation=predicate, evidence=text)
    rendered = render_span("document", text.encode(), _selector(text), relation=claim)
    assert (rendered.quote, rendered.support, rendered.review_hints) == (text, "verbatim", expected)


def test_relation_hints_ignore_fabricated_evidence_and_require_one_reported_quote() -> None:
    """A provider cannot silence a local warning by changing its reported quotation."""
    text = "Ann does not use Iris."
    relation = ExtractedRelation(
        head="Ann", tail="Iris", relation="uses", evidence="Ann uses Iris."
    )
    result = render_span("document", text.encode(), _selector(text), relation=relation)
    assert (result.quote, result.support, result.review_hints) == (
        text,
        "candidate_only",
        ("local_negation",),
    )
    with pytest.raises(ValidationError, match="one reported quote"):
        render_span(
            "document", text.encode(), _selector(text), reported_quote=text, relation=relation
        )


def test_normalized_names_keep_distinct_evidence_and_human_rejected_alias_pair() -> None:
    """Source grounding preserves distinct person IDs and a rejected pair in an alias triangle."""
    register_kg_schema(get_schema())
    people = tuple(
        KGEntityView(
            asset_ref=AssetRef(asset_type="kg_entity", asset_id=str(i), version="v1"),
            name=name,
            type="person",
        )
        for i, name in enumerate(("Café", "Cafe\u0301", "\uff23afé"))
    )
    anchors: list[EvidenceAnchor] = []
    for person in people:
        source_id = f"file-{person.asset_ref.asset_id}"
        selector = _selector(person.name, source_id=source_id)
        result = render_span(source_id, person.name.encode(), selector, reported_quote="CAFE\u0301")
        assert result.support == "normalized"
        anchors.append(
            EvidenceAnchor(
                asset_ref=AssetRef(asset_type="file", asset_id=source_id, version="v1"),
                content_revision=selector.raw_bytes_sha256,
                selector=TextSpan(start=selector.start, end=selector.end),
            )
        )
    pairs = tuple(
        Assertion(
            id=f"pair-{left}-{right}",
            subject=people[left].asset_ref,
            object=people[right].asset_ref,
            predicate="kg.same_as",
            status="rejected" if (left, right) == (0, 2) else "accepted",
            anchors=(anchors[left], anchors[right]),
            extractor=ExtractorRef(id="kg", version="1"),
            decided_by="reviewer",
            producer_event_id="event",
            run_id="run",
        )
        for left, right in combinations(range(3), 2)
    )
    graph = project_graph(KGQueryResult(entities=people), people, pairs, 10)
    assert len(graph.nodes) == 2
    assert all(not {"0", "2"}.issubset(node.members) for node in graph.nodes)
    assert {(pair.id, pair.status) for pair in pairs} == {
        ("pair-0-1", "accepted"),
        ("pair-0-2", "rejected"),
        ("pair-1-2", "accepted"),
    }
