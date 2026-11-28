# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise the caller-supplied knowledge previews through the production HTTP router."""

from __future__ import annotations

import hashlib
import json
import unicodedata
from typing import TYPE_CHECKING

import pytest

from datakeel.api.app import create_app
from tests.asgi_client import TestClient

if TYPE_CHECKING:
    from collections.abc import Iterator

    from datakeel.storage.database import Database

_SPAN = "/api/kg/grounding/verify-span"
_SEARCH = "/api/kg/grounding/hybrid-search"
_LAYOUT = "/api/datasheets/interchange/chunk-preview"
_MEMORY = "/api/memory/retention/inspect"
_SOURCE = "🙂 Cafe\u0301\nWidget does not use Atlas.\n"
_QUOTE = "Widget does not use Atlas."


@pytest.fixture
def client(db: Database) -> Iterator[TestClient]:
    """Use the same registration and error mapping as the workbench pages."""
    with TestClient(create_app(db)) as http:
        yield http


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _selector() -> dict[str, object]:
    nfc = unicodedata.normalize("NFC", _SOURCE)
    start = nfc.index(_QUOTE)
    return {
        "source_id": "note",
        "raw_bytes_sha256": _digest(_SOURCE),
        "nfc_text_sha256": _digest(nfc),
        "start": start,
        "end": start + len(_QUOTE),
    }


def _span() -> dict[str, object]:
    return {"source_id": "note", "source_text": _SOURCE, "selector": _selector()}


@pytest.mark.parametrize(
    ("reported", "support"),
    [
        (_QUOTE, "verbatim"),
        (_QUOTE.upper(), "normalized"),
        ("Atlas uses Widget.", "candidate_only"),
    ],
)
def test_span_always_renders_server_slice(client: TestClient, reported: str, support: str) -> None:
    """Returning the NFC slice and its hints is independent of reported evidence quality."""
    relation = {"head": "Atlas", "relation": "uses", "tail": "Widget", "evidence": reported}
    result = client.post(_SPAN, json={**_span(), "relation": relation})
    assert result.status_code == 200, result.text
    assert result.json() == {
        "selector": _selector(),
        "quote": _QUOTE,
        "support": support,
        "review_hints": ["local_negation", "roles_reversed"],
    }


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("raw_bytes_sha256", _digest(unicodedata.normalize("NFC", _SOURCE))),
        ("nfc_text_sha256", _digest(_SOURCE)),
        ("source_id", "other-note"),
        ("end", 120),
        ("start", True),
    ],
)
def test_selector_must_match_exact_source(client: TestClient, field: str, bad: object) -> None:
    """Reject stale bytes, the wrong coordinate space and out-of-bounds offsets."""
    payload = {**_span(), "selector": {**_selector(), field: bad}}
    assert client.post(_SPAN, json=payload).status_code == 422


def _edge(source: str, target: str, status: str = "accepted") -> dict[str, str]:
    return {
        "id": f"{source}-{target}",
        "head": source,
        "tail": target,
        "predicate": "kg.uses",
        "status": status,
    }


def _graph() -> dict[str, object]:
    return {
        "query": {"text": "atlas", "max_candidates": 5, "max_neighbors": 1},
        "candidates": [
            {"id": key, "name": name}
            for key, name in [
                ("a", "Atlas"),
                ("b", "Atlas Studio"),
                ("c", "Beacon"),
                ("d", "Delta"),
                ("e", "Echo"),
            ]
        ],
        "edges": [_edge("a", "b"), _edge("a", "c"), _edge("c", "d"), _edge("a", "e", "rejected")],
    }


def test_search_fuses_each_channel_once_and_bounds_expansion(client: TestClient) -> None:
    """A dual-channel hit outranks the exact lexical match, with an identifiable seed."""
    result = client.post(_SEARCH, json=_graph())
    assert result.status_code == 200, result.text
    first, second = result.json()["hits"]
    assert [first["entity"]["name"], second["entity"]["name"]] == ["Atlas Studio", "Atlas"]
    assert (first["lexical_rank"], first["neighbor_rank"]) == (2, 1)
    assert first["score"] == pytest.approx(1 / 62 + 1 / 61)
    assert first["neighbor_witness"]["seed_id"] == "a"
    assert second["neighbor_rank"] is None

    query = {"text": "atlas", "max_neighbors": 8}
    hits = client.post(_SEARCH, json={**_graph(), "query": query}).json()["hits"]
    assert {item["entity"]["name"] for item in hits} == {"Atlas", "Atlas Studio", "Beacon"}
    neighbor = next(item for item in hits if item["entity"]["name"] == "Beacon")
    assert neighbor["lexical_rank"] is None
    assert neighbor["neighbor_witness"]["assertion_id"] == "a-c"
    lexical = client.post(_SEARCH, json={**_graph(), "query": {**query, "max_neighbors": 0}})
    assert all(hit["neighbor_rank"] is None for hit in lexical.json()["hits"])


def _document() -> str:
    box = {"left": 2, "top": 10, "right": 80, "bottom": 24}
    return (
        json.dumps(
            {
                "schema_version": "1",
                "adapter_version": "layout-v1",
                "source_id": "layout-sample",
                "pages": [{"page_no": page, "width": 100, "height": 200} for page in (1, 2)],
                "blocks": [
                    {
                        "block_id": "h",
                        "kind": "heading",
                        "page_no": 1,
                        "bbox": box,
                        "level": 1,
                        "text": "Cafe\u0301",
                    },
                    {
                        "block_id": "t",
                        "kind": "table",
                        "page_no": 2,
                        "bbox": box,
                        "rows": [["K", "V"], ["A", "1"], ["B", "2"], ["C", "3"]],
                    },
                ],
            },
            ensure_ascii=False,
        )
        + "\n"
    )


def test_layout_preserves_byte_identity_and_split_table_geometry(client: TestClient) -> None:
    """Map chunks with repeated headers to their original page, row spans and heading."""
    doc = _document()
    text = "Café\n\nK\tV\nA\t1\nB\t2\nC\t3"
    request = {"document": doc, "max_chars": 7, "max_tokens": 20, "span": {"start": 6, "end": 7}}
    result = client.post(_LAYOUT, json=request)
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["projection"]["text"] == text
    assert body["projection"]["raw_bytes_sha256"] == _digest(doc)
    assert body["projection"]["nfc_text_sha256"] == _digest(text)
    (located,) = body["geometry"]
    assert (located["block_id"], located["page_no"], located["bbox"]["left"]) == ("t", 2, 2)
    heading, *tables = body["chunks"]
    assert heading["page_numbers"] == [1]
    assert [chunk["text"] for chunk in tables] == ["K\tV\nA\t1", "K\tV\nB\t2", "K\tV\nC\t3"]
    for chunk in tables:
        assert chunk["heading_path"] == ["Café"]
        assert chunk["table_integrity"] == "row_split"
        assert chunk["page_numbers"] == [2]
        assert chunk["text"] == "".join(text[s["start"] : s["end"]] for s in chunk["source_spans"])

    separator = client.post(_LAYOUT, json={**request, "span": {"start": 4, "end": 6}})
    assert separator.json()["geometry"] == []


def _pair(left: str = "Allow exports.", right: str = "Allow exports.") -> dict[str, object]:
    return {"left": {"content": left}, "right": {"content": right}}


@pytest.mark.parametrize(
    ("left", "right", "reason"),
    [
        ("Exports are enabled.", "Exports are disabled.", "polarity"),
        ("系统允许导出。", "系统禁止导出。", "polarity"),
        ("Keep files for 14 days.", "Keep files for 60 days.", "numeric"),
        (
            '{"subject":"cache","predicate":"ttl","value":3}',
            '{"subject":"cache","predicate":"ttl","value":4}',
            "slot:value",
        ),
        ("系统允许导出。", "系统允许导出。", None),
    ],
)
def test_conflict_veto_inspects_without_writing(
    client: TestClient, left: str, right: str, reason: str | None
) -> None:
    """Return the conflict dimension and leave the persistent memory list untouched."""
    result = client.post(_MEMORY, json={**_pair(left, right), "days": 1})
    assert result.status_code == 200, result.text
    assert result.json()["reason"] == reason
    assert result.json()["veto"] is (reason is not None)
    assert client.get("/api/agent/memories").json() == []


def test_retention_curves_and_segment_transitions(client: TestClient) -> None:
    """Three reference half-lives, real use gains, and continuous demotion use the same clock."""
    payload = {
        **_pair(),
        "initial_level": "ephemeral",
        "initial_strength": 1.5,
        "days": 65,
        "use_days": [0, 0],
    }
    result = client.post(_MEMORY, json=payload)
    assert result.status_code == 200, result.text
    points = result.json()["points"]
    assert [p["day"] for p in points] == list(range(66))
    for day, level in [(3, "ephemeral"), (14, "standard"), (60, "durable")]:
        assert points[day][level] == pytest.approx(0.75)
    initial = points[0]
    assert initial["before_level"] == "ephemeral"
    assert initial["level"] == "standard"
    assert initial["strength"] > initial["before_strength"]
    assert points[1]["strength"] == pytest.approx(initial["strength"] * 2 ** (-1 / 14))
    demotion = next(p for p in points[1:] if p["before_level"] != p["level"])
    assert (demotion["before_level"], demotion["level"]) == ("standard", "ephemeral")
    assert demotion["before_strength"] == pytest.approx(demotion["strength"])
    assert points[demotion["day"] + 1]["strength"] == pytest.approx(
        demotion["strength"] * 2 ** (-1 / 3)
    )
    assert client.post(_MEMORY, json=payload).json() == result.json()


def test_two_promotions_on_one_day_are_reported_separately(client: TestClient) -> None:
    """Preserve intermediate tiers even when they fall between daily samples."""
    result = client.post(
        _MEMORY,
        json={**_pair(), "initial_level": "ephemeral", "days": 180, "use_days": [0] * 8},
    )
    assert result.status_code == 200, result.text
    events = result.json()["transitions"]
    assert [(x["cause"], x["from_level"], x["to_level"]) for x in events] == [
        ("use", "ephemeral", "standard"),
        ("use", "standard", "durable"),
        ("decay", "durable", "standard"),
        ("decay", "standard", "ephemeral"),
    ]
    assert [x["day"] for x in events[:2]] == [0, 0]
    assert all(x["before_strength"] == x["strength"] for x in events[2:])


def test_sampling_preserves_exact_demotion_boundary(client: TestClient) -> None:
    """Daily observations leave the original segment anchor intact until a level change."""
    result = client.post(
        _MEMORY, json={**_pair(), "initial_level": "durable", "initial_strength": 1.5, "days": 61}
    )
    points = result.json()["points"]
    assert points[59]["level"] == "durable"
    assert (points[60]["level"], points[60]["strength"]) == ("standard", 0.75)
    assert points[61]["strength"] == pytest.approx(0.75 * 2 ** (-1 / 14))


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        (_SPAN, {**_span(), "unexpected": 1}),
        (_SEARCH, {**_graph(), "query": {"text": "x", "max_candidates": 9999}}),
        (_SEARCH, {**_graph(), "edges": [_edge("a", "absent")]}),
        (_LAYOUT, {"document": _document(), "max_chars": False}),
        (_LAYOUT, {"document": _document(), "max_chars": 2}),
        (_LAYOUT, {"document": _document(), "span": {"start": 0, "end": 9999}}),
        (
            _LAYOUT,
            {"document": _document().replace('"schema_version":', '"x":1,"x":2,"schema_version":')},
        ),
        (_MEMORY, {**_pair(), "days": 1, "use_days": [2]}),
        (_MEMORY, {**_pair(), "left": {"content": " "}}),
        (_MEMORY, {**_pair(), "right": {"content": "ok", "unexpected": 1}}),
    ],
)
def test_invalid_preview_returns_422(client: TestClient, path: str, payload: object) -> None:
    """Reject unknown fields, invalid budgets and inconsistent nested inputs before preview."""
    assert client.post(path, json=payload).status_code == 422


def test_oversize_streaming_request_rejected(client: TestClient) -> None:
    """A chunked request has the same size ceiling even with no declared content length."""
    chunk = b" " * (64 * 1024)
    result = client.post(
        _MEMORY, content=(chunk for _ in range(5)), headers={"Content-Type": "application/json"}
    )
    assert result.status_code == 413
