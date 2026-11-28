# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Find model quotations while preserving source Unicode code-point intervals."""

from itertools import pairwise
from unicodedata import combining, normalize

from datakeel.core.errors import ValidationError
from datakeel.core.evidence_models import TextSpan
from datakeel.core.kg_grounding_models import ReplayQuoteMatch
from datakeel.core.kg_product import KGSource


def quote_key(text: str) -> str:
    """Compare complete quotations using compatibility, case and whitespace folding."""
    return "".join(normalize("NFKC", text).casefold().split())


def _occurrences(text: str, quote: str) -> tuple[TextSpan, ...]:
    result: list[TextSpan] = []
    position = text.find(quote)
    while position >= 0:
        result.append(TextSpan(start=position, end=position + len(quote)))
        position = text.find(quote, position + 1)
    return tuple(result)


def _normalized(text: str) -> tuple[str, list[tuple[int, int]]]:
    normalized: list[str] = []
    offsets: list[tuple[int, int]] = []
    boundaries = [0]
    for index in range(1, len(text)):
        character = text[index]
        if combining(normalize("NFKD", character)[0]):
            continue
        if not character.isascii():
            prefix = text[boundaries[-1] : index]
            if normalize("NFKC", prefix + character) != normalize("NFKC", prefix) + normalize(
                "NFKC", character
            ):
                continue  # The pair composes across this boundary, e.g. adjacent Hangul jamo.
        boundaries.append(index)
    for start, end in pairwise([*boundaries, len(text)]):
        tokens = quote_key(text[start:end])
        normalized.append(tokens)
        offsets.extend([(start, end)] * len(tokens))
    return "".join(normalized), offsets


def find_spans(text: str, quote: str) -> tuple[TextSpan, ...]:
    """Prefer exact quotation matches, otherwise map NFKC/case/space matches to source."""
    if not quote.strip():
        return ()
    return _occurrences(text, quote) or _normalized_spans(text, quote)


def _normalized_spans(text: str, quote: str) -> tuple[TextSpan, ...]:
    source, offsets = _normalized(text)
    needle = quote_key(quote)
    if not needle:
        return ()
    return tuple(
        TextSpan(start=offsets[span.start][0], end=offsets[span.end - 1][1])
        for span in _occurrences(source, needle)
        if quote_key(text[offsets[span.start][0] : offsets[span.end - 1][1]]) == needle
    )


def locate_replay_quote(source: KGSource, quote: str) -> ReplayQuoteMatch:
    """Bind a unique legacy match to its block and record its match strength."""
    start = source.block_start
    end = len(source.text) if source.block_end is None else source.block_end
    if not 0 <= start <= end <= len(source.text):
        msg = "Extraction block is outside the source"
        raise ValidationError(msg)
    matches = find_spans(source.text[start:end], quote)
    if len(matches) != 1:
        return ReplayQuoteMatch()
    span = TextSpan(start=start + matches[0].start, end=start + matches[0].end)
    return ReplayQuoteMatch(
        span=span,
        support="verbatim" if source.text[span.start : span.end] == quote else "normalized",
    )


def nearest_span(spans: tuple[TextSpan, ...], evidence: TextSpan | None) -> TextSpan | None:
    """Choose the occurrence nearest the quotation, breaking equal distances forward."""
    if not spans:
        return None
    if evidence is None:
        return min(spans, key=lambda span: span.start)
    return min(
        spans,
        key=lambda span: (max(evidence.start - span.end, span.start - evidence.end, 0), span.start),
    )


def entity_spans(text: str, names: tuple[str, ...]) -> tuple[TextSpan, ...]:
    """Collect every supported spelling occurrence in stable document order."""
    spans = {
        (span.start, span.end): span
        for name in names
        if name.strip()
        for span in (*_occurrences(text, name), *_normalized_spans(text, name))
    }
    return tuple(spans[key] for key in sorted(spans))
