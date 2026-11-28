# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Hand-annotated boundaries and independent negatives for the strict-v1 audit profile."""

import json

import pytest

from datakeel.core.subdocument_models import SubdocumentRequest
from datakeel.llm_data.subdocument_units import Unit, iter_units

_EVERY_LENGTH = SubdocumentRequest(min_unit_chars=1)


def _units(value: object, request: SubdocumentRequest = _EVERY_LENGTH) -> list[Unit]:
    return list(iter_units(json.dumps(value).encode(), request))


def test_unicode_spans_are_offsets_in_original_decoded_text() -> None:
    """Composition and folded whitespace preserve the witness to the original characters."""
    text = "  Cafe\u0301\t42.\r\n仍未完成🦦\r\n \t\r\nCafé 42. 仍未完成🦦"
    first = "  Cafe\u0301\t42.\r\n仍未完成🦦"
    second = "Café 42. 仍未完成🦦"
    units = _units({"text": text, "memo": "ignore metadata"})
    assert units == [
        Unit("/text", 0, len(first), "prose", second, "eligible"),
        Unit("/text", text.index(second), len(text), "prose", second, "eligible"),
    ]


def test_strict_numeric_and_polarity_facts_do_not_collapse() -> None:
    """Case, punctuation, signs, numeric constants, and negation distinguish exact units."""
    paragraphs = ["pH = -7.1", "pH = 7.1", "pH != 7.1", "pH = 7.2", "PH = 7.1", "pH ≠ 7.1"]
    assert [unit.normalized for unit in _units({"text": "\n\n".join(paragraphs)})] == paragraphs


def test_longer_fences_and_code_contents_are_exact() -> None:
    """A shorter or differently marked inner fence cannot close or split the unit."""
    code = "  ````py\r\nx = 'Cafe\u0301'\r\n```\r\n~~~\r\n\r\n  print(x)  \r\n`````  "
    text = f"prose\r\n{code}\r\nnext"
    units = _units({"instruction": "ask", "input": "", "output": text})
    assert [(x.field, x.kind, x.normalized) for x in units] == [
        ("/instruction", "prose", "ask"),
        ("/output", "prose", "prose"),
        ("/output", "code", code),
        ("/output", "prose", "next"),
    ]
    assert text[units[2].start : units[2].end] == code


def test_unclosed_fence_cannot_consume_part_of_another_turn() -> None:
    """Every message and rich-text block starts with independent paragraph and fence state."""
    value = {
        "messages": [
            {"role": "user", "content": "question\n~~~sql\nselect 7"},
            {
                "role": "assistant",
                "content": [{"type": "text", "text": "answer"}, {"type": "text", "text": "~~~,,"}],
            },
        ],
    }
    assert [(u.field, u.normalized, u.status) for u in _units(value)] == [
        ("/messages/0/content", "question", "eligible"),
        ("/messages/0/content", "", "unclosed_fence"),
        ("/messages/1/content/0/text", "answer", "eligible"),
        ("/messages/1/content/1/text", "", "unclosed_fence"),
    ]


def test_preference_turns_refer_to_physical_locations() -> None:
    """An implicit prompt shared across preference branches has two real occurrences."""
    question = {"role": "user", "content": "question"}
    answer = {"role": "assistant", "content": "answer"}
    value = {"chosen": [question, answer], "rejected": [question, answer], "tag": "unused"}
    assert [(u.field, u.normalized) for u in _units(value)] == [
        ("/chosen/0/content", "question"),
        ("/chosen/1/content", "answer"),
        ("/rejected/0/content", "question"),
        ("/rejected/1/content", "answer"),
    ]


def test_limits_apply_before_and_after_normalization() -> None:
    """Genuine short boilerplate, overlong input, and overlong NFC all have explicit labels."""
    request = SubdocumentRequest(min_unit_chars=2, max_unit_chars=3)
    # U+0344 expands to two code points in NFC.
    units = _units({"text": "a\n\nxyz\n\na   b\n\n\u0344\u0344"}, request)
    assert [(u.normalized, u.status) for u in units] == [
        ("", "short"),
        ("xyz", "eligible"),
        ("", "oversized_unit"),
        ("", "oversized_unit"),
    ]


@pytest.mark.parametrize(
    "raw",
    [
        b'{"messages":[{"role":"user","content":"prefix"},{"role":"assistant","content":42}]}',
        b'{"messages":[],"text":"cannot fall back to metadata"}',
        b'{"instruction":"valid prefix","output":42}',
        b'{"text":"first","text":"second"}',
        b'{"text":"line", "nested":{"k":1, "k":2}}',
        b'{"text":"bad\\udfff"}',
        b'{"text":"prefix","metadata":["bad\\udcff"]}',
        b'{"text":"prefix","metadata":1e10000}',
        b'{"tag":"missing field"}',
        b'{"text":NaN}',
        b'{"text":"\xff"}',
    ],
)
def test_malformed_input_yields_no_prefix(raw: bytes) -> None:
    """Reject ambiguous selectors, invalid characters and malformed records before indexing."""
    with pytest.raises((TypeError, ValueError)):
        next(iter_units(raw, _EVERY_LENGTH))


def test_tool_arguments_and_metadata_are_excluded() -> None:
    """Only declared visible content leaves count, including tool result content."""
    call = {"id": "c", "type": "function", "function": {"name": "find", "arguments": "{}"}}
    value = {
        "messages": [
            {"role": "user", "content": "question"},
            {"role": "assistant", "content": None, "tool_calls": [call]},
            {"role": "tool", "content": "result", "tool_call_id": "c"},
            {"role": "assistant", "content": "answer"},
        ],
        "text": "metadata in a recognized training record",
    }
    assert [u.normalized for u in _units(value)] == ["question", "result", "answer"]
