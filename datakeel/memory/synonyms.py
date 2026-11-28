# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Deterministic bilingual expansion into shared, non-recursive canonical tokens."""

import re
import unicodedata
from collections import defaultdict
from functools import cache

from datakeel.memory.tokenization import tokenize
from datakeel.memory.vocabulary import MemoryConcept, load_concepts

CORE_CONCEPTS = (
    MemoryConcept(canonical="metric", aliases=("指标", "度量", "metrics")),
    MemoryConcept(canonical="definition", aliases=("口径", "定义", "definitions")),
    MemoryConcept(canonical="quality", aliases=("质量", "数据质量", "data quality")),
    MemoryConcept(canonical="threshold", aliases=("阈值", "门槛", "thresholds")),
    MemoryConcept(
        canonical="cross split leakage",
        aliases=("跨划分泄漏", "跨切分泄漏", "跨划分泄露", "split contamination"),
    ),
    MemoryConcept(canonical="leakage", aliases=("泄漏", "泄露", "data leakage")),
    MemoryConcept(canonical="split", aliases=("划分", "切分", "splits")),
    MemoryConcept(canonical="lineage", aliases=("血缘", "数据血缘", "data lineage")),
    MemoryConcept(canonical="governance", aliases=("治理", "数据治理", "data governance")),
    MemoryConcept(canonical="privacy", aliases=("隐私",)),
    MemoryConcept(canonical="redaction", aliases=("脱敏", "redact", "redacted")),
    MemoryConcept(canonical="approve", aliases=("审批", "批准", "approval")),
    MemoryConcept(canonical="reject", aliases=("拒绝", "驳回", "rejection")),
    MemoryConcept(canonical="audit", aliases=("审计",)),
    MemoryConcept(canonical="dataset", aliases=("数据集", "datasets")),
    MemoryConcept(canonical="east china", aliases=("华东区", "华东地区")),
)


def _normalize(text: str) -> str:
    return " ".join(re.sub(r"[_-]+", " ", unicodedata.normalize("NFKC", text).casefold()).split())


def _phrase_pattern(phrase: str) -> str:
    left = r"(?<![a-z0-9])" if phrase[0].isascii() and phrase[0].isalnum() else ""
    right = r"(?![a-z0-9])" if phrase[-1].isascii() and phrase[-1].isalnum() else ""
    return left + re.escape(phrase) + right


@cache
def _lexicon() -> tuple[re.Pattern[str], dict[str, str]]:
    candidates: defaultdict[str, set[str]] = defaultdict(set)
    for concept in (*load_concepts(), *CORE_CONCEPTS):
        canonical = _normalize(concept.canonical)
        for alias in (concept.canonical, *concept.aliases):
            if phrase := _normalize(alias):
                candidates[phrase].add(canonical)
    # Ambiguous aliases (for example 营业额) must not merge distinct business metrics.
    aliases = {
        phrase: next(iter(values)) for phrase, values in candidates.items() if len(values) == 1
    }
    ordered = sorted(aliases, key=lambda phrase: (-len(phrase), phrase))
    return re.compile("|".join(_phrase_pattern(phrase) for phrase in ordered)), aliases


def expanded_tokens(text: str) -> list[str]:
    """Match longest phrases once, retaining two-token evidence and unknown literal text.

    Aliases share canonical tokens instead of appending every synonym. A repeated
    one-word synonym therefore cannot inflate the minimum distinct-token overlap.
    """
    pattern, aliases = _lexicon()
    normalized = pattern.sub(lambda match: f" {aliases[match.group()]} ", _normalize(text))
    return tokenize(normalized)
