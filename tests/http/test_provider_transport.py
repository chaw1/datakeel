# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Preserve provider URL rules, parameter placement and byte transport behavior."""

from collections.abc import Iterator
from typing import Literal

import httpx
import httpx2
import pytest
from pydantic import JsonValue

from datakeel.core.agent_models import ConversationCreate
from datakeel.core.errors import ValidationError
from datakeel.core.settings import Settings
from datakeel.http.provider_transport import _base_url, _openai_parameters, _Transport


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
@pytest.mark.parametrize("modern", [False, True])
def test_base_url_when_configured_preserves_explicit_and_legacy_resolution(
    provider: Literal["openai", "anthropic"], *, modern: bool
) -> None:
    """Strip trailing slashes only for modern URLs and exact endpoints only for legacy URLs."""
    suffix = "/chat/completions" if provider == "openai" else "/v1/messages"
    settings = Settings().model_copy(
        update={
            f"{provider}_base_url": "https://fixture.invalid/custom/v1///" if modern else None,
            f"{provider}_url": "https://fixture.invalid/legacy" + suffix,
        }
    )
    expected = "https://fixture.invalid/custom/v1" if modern else "https://fixture.invalid/legacy"
    assert _base_url(ConversationCreate(provider=provider), settings) == expected


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
@pytest.mark.parametrize(
    "legacy", ["https://fixture.invalid/custom", "https://fixture.invalid/v1/messages/"]
)
def test_base_url_when_legacy_endpoint_nonstandard_preserves_validation_error(
    provider: Literal["openai", "anthropic"], legacy: str
) -> None:
    """Reject nonstandard legacy endpoints with the established typed error and message."""
    settings = Settings().model_copy(
        update={f"{provider}_base_url": None, f"{provider}_url": legacy}
    )
    with pytest.raises(
        ValidationError,
        match=r"^Deprecated provider URL must end with the standard endpoint; use BASE_URL$",
    ):
        _base_url(ConversationCreate(provider=provider), settings)


@pytest.mark.parametrize(
    ("parameters", "expected"),
    [
        ({}, {}),
        ({"reasoning_effort": "low"}, {"reasoning_effort": "low"}),
        ({"enable_thinking": False}, {"extra_body": {"enable_thinking": False}}),
        (
            {"reasoning_effort": None, "vendor": {"nested": [1, True]}},
            {
                "reasoning_effort": None,
                "extra_body": {"vendor": {"nested": [1, True]}},
            },
        ),
    ],
)
def test_openai_parameters_when_partitioned_preserves_native_and_vendor_values(
    parameters: dict[str, JsonValue], expected: dict[str, object]
) -> None:
    """Keep native reasoning separate and leave the caller's mapping unchanged."""
    before = parameters.copy()
    assert _openai_parameters(parameters) == expected
    assert parameters == before


def test_transport_when_bridging_preserves_request_and_decoded_response() -> None:
    """Forward bytes and repeated headers while removing stale encoding and length headers."""
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            202, content=b"generated", headers=[("X-Reply", "one"), ("X-Reply", "two")]
        )

    with (
        httpx.Client(transport=httpx.MockTransport(respond)) as source,
        httpx2.Client(transport=_Transport(source)) as client,
    ):
        response = client.post(
            "https://fixture.invalid/v1",
            content=b"payload",
            headers=[("X-Repeat", "one"), ("X-Repeat", "two")],
        )
    assert response.status_code == 202
    assert response.content == b"generated"
    assert response.headers.get_list("x-reply") == ["one", "two"]
    assert "content-length" not in response.headers
    assert "content-encoding" not in response.headers
    assert requests[0].content == b"payload"
    assert requests[0].headers.get_list("x-repeat") == ["one", "two"]


class TimeoutStream(httpx.SyncByteStream):
    """Raise a fixture timeout only when the bridged response body is consumed."""

    def __iter__(self) -> Iterator[bytes]:
        """Fail during streaming rather than while opening the response."""
        yield b"prefix"
        message = "fixture timeout"
        raise httpx.ReadTimeout(message)


@pytest.mark.parametrize("streaming", [False, True])
def test_transport_when_source_times_out_preserves_timeout_translation(*, streaming: bool) -> None:
    """Both request-time and stream-time failures retain the HTTP generation's timeout type."""

    def respond(request: httpx.Request) -> httpx.Response:
        if not streaming:
            message = "fixture timeout"
            raise httpx.ConnectTimeout(message, request=request)
        return httpx.Response(200, stream=TimeoutStream())

    with (
        httpx.Client(transport=httpx.MockTransport(respond)) as source,
        httpx2.Client(transport=_Transport(source)) as client,
        pytest.raises(httpx2.ReadTimeout, match="Model transport timeout"),
    ):
        client.get("https://fixture.invalid/v1")
