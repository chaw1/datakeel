# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Locate strict-v1 prose paragraphs and complete fenced code in original JSON strings."""

import json
import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal, cast

from pydantic import JsonValue

from datakeel.core.subdocument_models import SubdocumentRequest
from datakeel.llm_data.parsing import parse_record

UnitKind = Literal["prose", "code"]
UnitStatus = Literal["eligible", "short", "oversized_unit", "unclosed_fence"]
_LINE = re.compile(r"([^\r\n]*)(?:\r\n|[\r\n]|$)")
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
_TRAINING_KEYS = frozenset({"chosen", "rejected", "messages", "instruction"})


@dataclass(frozen=True, slots=True)
class Unit:
    """Address a half-open Unicode span in one original, decoded JSON string."""

    field: str
    start: int
    end: int
    kind: UnitKind
    normalized: str
    status: UnitStatus


def _object(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    result = dict(pairs)
    if len(result) != len(pairs):
        message = "Duplicate JSON keys make source coordinates ambiguous"
        raise ValueError(message)
    return result


def _reject_constant(_value: str) -> float:
    message = "Non-finite JSON numbers are not supported"
    raise ValueError(message)


def _message_fields(value: list[JsonValue], root: str) -> Iterator[tuple[str, str]]:
    # parse_record validated each selected message and block before we use its original path.
    for index, raw_message in enumerate(value):
        content = cast("dict[str, JsonValue]", raw_message).get("content")
        field = f"/{root}/{index}/content"
        if isinstance(content, str):
            yield field, content
        elif isinstance(content, list):
            for offset, block in enumerate(content):
                text = cast("dict[str, JsonValue]", block)["text"]
                yield f"{field}/{offset}/text", cast("str", text)


def _fields(raw: bytes) -> Iterator[tuple[str, str]]:
    decoded = raw.decode("utf-8")
    value = cast(
        "JsonValue", json.loads(decoded, object_pairs_hook=_object, parse_constant=_reject_constant)
    )
    if isinstance(value, dict) and _TRAINING_KEYS.isdisjoint(value):
        text = value.get("text")
        if not isinstance(text, str):
            message = "A plain record requires a string text field"
            raise TypeError(message)
        # Validate even unselected metadata before accepting any witness from the record.
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        yield "/text", text
        return
    del value
    parsed = parse_record(decoded)
    if parsed.issues:
        message = "Incomplete or inconsistent training record"
        raise ValueError(message)
    if parsed.format == "instruction":
        keys = ("instruction", "input", "output")
    elif parsed.format == "messages":
        keys = ("messages",)
    else:
        context = "prompt" if "prompt" in parsed.payload else "messages"
        keys = (context, "chosen", "rejected")
    for key in keys:
        branch = parsed.payload.get(key)
        if isinstance(branch, str):
            yield f"/{key}", branch
        elif isinstance(branch, list):
            yield from _message_fields(branch, key)


def _opening_marker(line: str) -> str:
    marker = _FENCE.fullmatch(line)
    if marker is None:
        return ""
    run, info = marker.groups()
    if run.startswith("`") and "`" in info:
        return ""
    return run


def _closes(line: str, marker: str) -> bool:
    match = _FENCE.fullmatch(line)
    return bool(match and match[1].startswith(marker) and not match[2].strip(" \t"))


def _spans(text: str) -> Iterator[tuple[int, int, UnitKind, bool]]:
    marker = ""
    start: int | None = None
    end = 0
    for match in _LINE.finditer(text):
        if match.start() == match.end():
            break
        line = match[1]
        if marker:
            if start is not None and _closes(line, marker):
                yield start, match.end(1), "code", True
                marker, start = "", None
            continue
        marker = _opening_marker(line)
        if marker or not line.strip():
            if start is not None:
                yield start, end, "prose", True
            start = match.start() if marker else None
        else:
            if start is None:
                start = match.start()
            end = match.end(1)
    if start is not None:
        if marker:
            yield start, len(text), "code", False
        else:
            yield start, end, "prose", True


def iter_units(raw: bytes, request: SubdocumentRequest) -> Iterator[Unit]:
    """Stream one validated physical record. Short and incomplete units carry no text."""
    for field, text in _fields(raw):
        for start, end, kind, closed in _spans(text):
            normalized = ""
            if not closed:
                status: UnitStatus = "unclosed_fence"
            elif end - start > request.max_unit_chars:
                status = "oversized_unit"
            else:
                normalized = text[start:end]
                if kind == "prose":
                    normalized = " ".join(unicodedata.normalize("NFC", normalized).split())
                status = "eligible"
                if len(normalized) < request.min_unit_chars:
                    status = "short"
                elif len(normalized) > request.max_unit_chars:
                    status = "oversized_unit"
            yield Unit(field, start, end, kind, normalized if status == "eligible" else "", status)
