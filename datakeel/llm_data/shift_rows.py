# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Project one private training row into exact document, counting and review domains."""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, NamedTuple, cast
from uuid import UUID

from datakeel.llm_data.parsing import parse_record

if TYPE_CHECKING:
    from pydantic import JsonValue

    from datakeel.core.corpus_shift import ShiftFile
    from datakeel.core.llm_data_models import ParsedTrainingRecord

_MAX_ID_CHARS = 256
_UUID_VERSION = 4


class ShiftRow(NamedTuple):
    """Keep private document identity and exact projected-content digest inside scratch."""

    identity: str
    cluster: bytes
    category: str
    review_ref: str | None
    domains: tuple[tuple[str, int], ...]


def _review_ref(value: JsonValue) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            identifier = UUID(value)
        except ValueError:
            pass
        else:
            if identifier.version == _UUID_VERSION and str(identifier) == value:
                return value
    msg = "review_ref must be a canonical lowercase UUIDv4"
    raise ValueError(msg)


def _category(value: JsonValue, fallback: str, categories: frozenset[str]) -> str:
    if value is None:
        return fallback
    if isinstance(value, str):
        return value if value == "unknown" or value in categories else "overflow"
    msg = "Row category must be a label"
    raise ValueError(msg)


def _sft_turns(messages: list[JsonValue]) -> list[JsonValue]:
    # The shared parser already validated every turn, block, function and call reference.
    result: list[JsonValue] = []
    call_order: dict[str, int] = {}
    for turn in cast("list[dict[str, JsonValue]]", messages):
        content = turn.get("content")
        if isinstance(content, list):
            blocks = cast("list[dict[str, str]]", content)
            content = "\n".join(block["text"] for block in blocks)
        calls: list[JsonValue] = []
        for call in cast("list[dict[str, JsonValue]]", turn.get("tool_calls") or []):
            function = cast("dict[str, str]", call["function"])
            call_order[cast("str", call["id"])] = len(call_order)
            calls.append([function["name"], function["arguments"]])
        position = call_order[cast("str", turn["tool_call_id"])] if turn["role"] == "tool" else None
        result.append([turn["role"], content or "", calls, position])
    return result


def _unique_object(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    result = dict(pairs)
    if len(result) != len(pairs):
        msg = "Duplicate JSONL object key"
        raise ValueError(msg)
    return result


def _check_format(row: ParsedTrainingRecord) -> None:
    # A preference row may use the messages field for its shared context.
    payload = row.payload
    has_pair = "chosen" in payload or "rejected" in payload
    has_instruction = "instruction" in payload
    if (
        (has_pair and row.format != "preference")
        or (has_instruction and row.format != "instruction")
        or (row.format == "instruction" and "messages" in payload)
    ):
        msg = "Training row contains conflicting format markers"
        raise ValueError(msg)


def _projection(
    row: ParsedTrainingRecord,
) -> tuple[tuple[JsonValue, ...], tuple[tuple[str, int], ...]]:
    if row.format == "messages":
        messages = row.payload["messages"]
        if not isinstance(messages, list):
            msg = "SFT requires message turns"
            raise ValueError(msg)
        return (row.format, _sft_turns(messages)), (
            ("sft_documents", 1),
            ("sft_messages", len(messages)),
            ("sft_text_characters", len(row.text)),
        )
    if row.format == "instruction":
        fields = row.payload["instruction"], row.payload.get("input", ""), row.answer
        return (row.format, *fields), (
            ("instruction_documents", 1),
            ("instruction_prompts", 1),
            ("instruction_outputs", 1),
            ("instruction_prompt_characters", len(row.prompt)),
            ("instruction_output_characters", len(row.answer)),
        )
    return (row.format, row.prompt, row.answer, row.rejected), (
        ("preference_pairs", 1),
        ("preference_prompts", 1),
        ("preference_chosen", 1),
        ("preference_rejected", 1),
        ("preference_prompt_characters", len(row.prompt)),
        ("preference_chosen_characters", len(row.answer)),
        ("preference_rejected_characters", len(row.rejected)),
    )


def project_line(raw: bytes, file: ShiftFile, categories: frozenset[str]) -> ShiftRow:
    """Parse the selected grammar, refusing to publish incomplete or structurally invalid rows."""
    selected = "messages" if file.format == "sft" else file.format
    try:
        text = raw.decode("utf-8")
        json.loads(text, object_pairs_hook=_unique_object)
        row = parse_record(text, selected)
    except (ValueError, TypeError, RecursionError) as error:
        msg = "Invalid JSONL training row"
        raise ValueError(msg) from error
    _check_format(row)
    if row.issues:
        msg = "Invalid training structure for the declared format"
        raise ValueError(msg)
    identity = row.payload.get("id")
    if not isinstance(identity, str) or not identity.strip() or len(identity) > _MAX_ID_CHARS:
        msg = "Each document needs a nonblank stable string id of at most 256 characters"
        raise ValueError(msg)
    fields, domains = _projection(row)
    encoded = json.dumps(fields, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return ShiftRow(
        identity,
        hashlib.sha256(encoded.encode("utf-8")).digest(),
        _category(row.payload.get("category"), file.category, categories),
        _review_ref(row.payload.get("review_ref")),
        domains,
    )
