# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Render a frozen source selection and report independent, read-only review signals."""

import hashlib
import re
import unicodedata
from itertools import islice

from datakeel.core import kg_grounding_models as grounding
from datakeel.core.errors import ValidationError
from datakeel.core.evidence_models import TextSpan
from datakeel.core.kg_contracts import ExtractedRelation
from datakeel.kg.text import decode_text, normalize_name
from datakeel.kg.verification import quote_key

_CUES = {
    "uses": ("use", "used", "使用", "采用"),
    "owns": ("own", "owned", "maintains", "拥有", "负责", "维护"),
    "works_for": ("work for", "worked for", "任职于"),
    "located_in": ("is located in", "位于"),
    "part_of": ("is part of", "隶属于"),
    "computed_from": ("is computed from", "基于"),
    "derived_from": ("is derived from", "源于"),
}
_NEGATION = re.compile(
    r"^(?:(?:did|does|do|is|are|was|were) )?(?:not |no longer |never )"
    r"|^(?:did|does|do|is|are|was|were)n['\u2019]t |^(?:没有|并不|并未|不再|从未|从不|不|未)"
)


def quote_support(quote: str, reported_quote: str | None) -> grounding.SpanSupport:
    """Compare the entire slice, allowing NFKC, case folding and whitespace on replay."""
    if reported_quote is None:
        return "verbatim"
    if not reported_quote.strip():
        return "candidate_only"
    if quote == reported_quote:
        return "verbatim"
    return "normalized" if quote_key(quote) == quote_key(reported_quote) else "candidate_only"


def _word_char(char: str) -> bool:
    # Han text can adjoin a Latin name without a space.
    if not char or unicodedata.name(char, "").startswith("CJK "):
        return False
    return char.isalnum() or char == "_" or unicodedata.category(char).startswith("M")


def _mentions(text: str, name: str) -> tuple[re.Match[str], ...]:
    name = normalize_name(name).casefold()
    matches = (
        match
        for match in re.finditer(re.escape(name), text)
        if not (_word_char(name[:1]) and _word_char(text[match.start() - 1 : match.start()]))
        and not (_word_char(name[-1:]) and _word_char(text[match.end() : match.end() + 1]))
    )
    return tuple(islice(matches, 2))


def relation_review_hints(
    quote: str, relation: ExtractedRelation
) -> tuple[grounding.SpanReviewHint, ...]:
    """Check only an explicit predicate between two uniquely located local names."""
    text = normalize_name(quote).casefold()
    heads, tails = _mentions(text, relation.head), _mentions(text, relation.tail)
    hints: list[grounding.SpanReviewHint] = []
    if not heads:
        hints.append("head_missing")
    if not tails:
        hints.append("tail_missing")
    if len(heads) != 1 or len(tails) != 1:
        return tuple(hints)
    first, second = sorted((heads[0], tails[0]), key=lambda match: match.start())
    between = text[first.end() : second.start()].strip()
    negation = _NEGATION.match(between)
    cue = between[negation.end() :].strip() if negation else between
    predicate = relation.relation
    if cue in (predicate.replace("_", " "), *_CUES.get(predicate, ())):
        if negation:
            hints.append("local_negation")
        if first is tails[0]:
            hints.append("roles_reversed")
    return tuple(hints)


def render_span(
    source_id: str,
    raw_bytes: bytes,
    selector: grounding.SourceSpanSelector,
    *,
    reported_quote: str | None = None,
    relation: ExtractedRelation | None = None,
    block: TextSpan | None = None,
) -> grounding.RenderedSpan:
    """Verify server-owned UTF-8 bytes and render their selected NFC code points."""
    raw_digest = hashlib.sha256(raw_bytes).hexdigest()
    if selector.source_id != source_id or selector.raw_bytes_sha256 != raw_digest:
        msg = "Source identity or byte revision mismatch"
        raise ValidationError(msg)
    text = decode_text(raw_bytes)
    if selector.nfc_text_sha256 != hashlib.sha256(text.encode()).hexdigest():
        msg = "NFC text revision mismatch"
        raise ValidationError(msg)
    start, end = (block.start, block.end) if block else (0, len(text))
    if not 0 <= start <= selector.start < selector.end <= end <= len(text):
        msg = "Source span outside document or extraction block"
        raise ValidationError(msg)
    if relation is not None and reported_quote is not None:
        msg = "Provide one reported quote, either directly or in the relation"
        raise ValidationError(msg)
    quote = text[selector.start : selector.end]
    return grounding.RenderedSpan(
        selector=selector,
        quote=quote,
        support=quote_support(quote, relation.evidence if relation else reported_quote),
        review_hints=relation_review_hints(quote, relation) if relation else (),
    )
