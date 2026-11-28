# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Content-only conflict checks for bilingual text and explicitly declared facts."""

import json
import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import cache

from pydantic import Field, FiniteFloat

from datakeel.core.memory_models import MemoryEntry
from datakeel.core.models import BoundaryModel


class FactSlots(BoundaryModel):
    """Declare one fact by serializing this strict JSON object as ordinary memory content."""

    subject: str = Field(min_length=1)
    predicate: str = Field(min_length=1)
    value: str | int | FiniteFloat | bool | None = None
    time_validity: str | None = None
    polarity: str | bool | None = None
    scope: str | None = None


_SIGNED_NUMBER = r"[+-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:e[+-]?\d+)?"
_CHINESE_NUMBER = r"[负正]?[零〇一二两三四五六七八九十百千万亿]+(?:点[零〇一二三四五六七八九]+)?"
_ENGLISH_NUMBER = (
    r"(?<![a-z])(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|"
    r"fifty|sixty|seventy|eighty|ninety|hundred|thousand|million)(?![a-z])"
)
_QUANTITY = re.compile(
    r"(?P<relation><=|>=|!=|[<>=≤≥≠]|at least|at most|less than|more than|greater than|"
    r"no more than|no less than|at or above|at or below|above|below|before|after|"
    r"min(?:imum)?|max(?:imum)?|至少|至多|最多|不超过|不低于|低于|高于|超过|"
    r"小于等于|大于等于|小于|大于|早于|晚于|上限|下限|最少|最低|最高)?\s*"
    rf"(?P<number>{_SIGNED_NUMBER}|{_CHINESE_NUMBER}|{_ENGLISH_NUMBER})\s*"
    r"(?P<unit>%|‰|(?:[kmgt]i?b|bytes?|ms|s|sec(?:onds?)?|min(?:utes?)?|h|hrs?|hours?|"
    r"d|days?|kg|km|mbps|gbps|percent|per cent|times)(?![a-z])|毫秒|秒|分钟|小时|天|字节|次|个)?",
)
_POLARITY = re.compile(
    r"(?<![a-z])(?:not|no|never|without|cannot|[a-z]+n['\u2019]t|always|"
    r"enabl(?:e[ds]?|ing)|disabl(?:e[ds]?|ing)|"
    r"allow(?:s|ed|ing)?|permit(?:s|ted|ting)?|prohibit(?:s|ed|ing)?|"
    r"forbid(?:s|den|ding)?|den(?:y|ies|ied)|must|optional|required|"
    r"includ(?:e[ds]?|ing)|exclud(?:e[ds]?|ing)|contain(?:s|ed|ing)?|"
    r"positive|negative|affirmative|true|false|off)(?![a-z])|"
    r"不允许|不包含|不包括|不支持|不启用|不含|不得|禁止|禁用|关闭|排除|拒绝|"
    r"允许|许可|启用|开启|包含|包括|支持|必须|阳性|阴性|肯定|否定|为真|为假|含|不|未|无|没|"
    r"(?<=[=:])[ ]*[是否]|(?<=为)[是否]",
)
_WORD = re.compile(r"[a-z0-9_]+|[^\W\d_]", re.UNICODE)
_CONTEXT_CHARS = 80
_CONTEXT_TOKENS = 3


@dataclass(frozen=True)
class _DeclaredFact:
    slots: FactSlots
    precise_value: Decimal | None


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        msg = "A fact slot cannot be declared twice"
        raise ValueError(msg)
    return fields


def _declared_fact(content: str) -> _DeclaredFact | None:
    try:
        fields: dict[str, object] = json.loads(
            content, parse_float=Decimal, object_pairs_hook=_unique_fields
        )
        slots = FactSlots.model_validate(fields, strict=True)
    except (ValueError, InvalidOperation, RecursionError):
        return None
    # Distinct decimal thresholds can round to the same binary float.
    value = fields.get("value")
    return _DeclaredFact(slots, value if isinstance(value, Decimal) else None)


def _fact_reason(first: _DeclaredFact | None, second: _DeclaredFact | None) -> str | None:
    if first is None or second is None:
        return "fact_format"
    for slot in FactSlots.model_fields:
        a, b = getattr(first.slots, slot), getattr(second.slots, slot)
        if type(a) is not type(b) or a != b:
            return f"slot:{slot}"
    return "slot:value" if first.precise_value != second.precise_value else None


type _Quantity = tuple[str, Decimal | str, str]
type _Context = tuple[tuple[str, ...], tuple[str, ...]]


def _quantities(text: str) -> tuple[list[_Quantity], list[_Context]]:
    quantities: list[_Quantity] = []
    contexts: list[_Context] = []
    matches = list(_QUANTITY.finditer(text))
    for index, match in enumerate(matches):
        number = match["number"]
        # Keep arbitrary exponent spellings literal to avoid context/overflow limits.
        if re.search(r"\d", number) and "e" not in number:
            number = Decimal(number.replace(",", ""))
        # Bound contexts at adjacent quantities so e.g. 5.00 and 5 stay equivalent.
        start = matches[index - 1].end() if index else 0
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        before = tuple(_WORD.findall(text[start : match.start()])[-_CONTEXT_TOKENS:])
        after = tuple(_WORD.findall(text[match.end() : end])[:_CONTEXT_TOKENS])
        quantities.append((match["relation"] or "", number, match["unit"] or ""))
        contexts.append((before, after))
    return quantities, contexts


def _polarities(text: str) -> list[tuple[str, tuple[str, ...], tuple[str, ...]]]:
    markers: list[tuple[str, tuple[str, ...], tuple[str, ...]]] = []
    for match in _POLARITY.finditer(text):
        before = text[max(0, match.start() - _CONTEXT_CHARS) : match.start()]
        after = text[match.end() : match.end() + _CONTEXT_CHARS]
        markers.append(
            (
                match[0],
                tuple(_WORD.findall(before)[-_CONTEXT_TOKENS:]),
                tuple(_WORD.findall(after)[:_CONTEXT_TOKENS]),
            )
        )
    return markers


@dataclass(frozen=True)
class _TextEvidence:
    quantities: list[_Quantity]
    contexts: list[_Context]
    polarities: list[tuple[str, tuple[str, ...], tuple[str, ...]]]


def _text_evidence(content: str) -> _TextEvidence:
    folded = unicodedata.normalize("NFKC", content).casefold().replace("\N{MINUS SIGN}", "-")
    text = " ".join(folded.split())
    quantities, contexts = _quantities(text)
    return _TextEvidence(quantities, contexts, _polarities(text))


class ConflictVeto:
    """Compare candidates while sharing parsed evidence within one consolidation run."""

    def __init__(self) -> None:
        """Keep content caches local to this run, including failed fact parses."""
        self._text = cache(_text_evidence)
        self._fact = cache(_declared_fact)

    def reason(self, left: MemoryEntry, right: MemoryEntry) -> str | None:
        """Return the first mismatching factual dimension, without quoting user content."""
        if left.dataset_id != right.dataset_id:
            return "scope"
        a, b = left.content.strip(), right.content.strip()
        if a == b:
            return None
        if a.startswith("{") or b.startswith("{"):
            return _fact_reason(self._fact(a), self._fact(b))
        first, second = self._text(a), self._text(b)
        if first.quantities != second.quantities:
            return "numeric"
        if first.polarities != second.polarities:
            return "polarity"
        return "numeric" if first.contexts != second.contexts else None


def conflict_reason(left: MemoryEntry, right: MemoryEntry) -> str | None:
    """Inspect a single pair without retaining either entry beyond this call."""
    return ConflictVeto().reason(left, right)
