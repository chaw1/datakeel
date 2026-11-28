# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Local transports bypass credentials only for literal loopback endpoints."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import TYPE_CHECKING

import httpx
import pytest
import yaml

from datakeel.agent.factory import provider_session
from datakeel.agent.service import conversation_defaults
from datakeel.core.agent_models import ChatMessage, ConversationCreate, ModelRequest
from datakeel.core.errors import ValidationError
from datakeel.core.harness_models import TokenUsage
from datakeel.core.harness_pricing import reservation_cost, usage_cost
from datakeel.core.provider_settings import ProviderSettings
from datakeel.harness.pricing import get_price
from datakeel.http.provider_transport import is_loopback_url
from datakeel.routing.config import load_config, price_for, validate_config
from datakeel.runtime.chat_provider import model_provider

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://127.0.0.1:11434/v1",
        "http://localhost:1234/v1",
        "http://[::1]:8000/v1",
    ],
)
def test_local_without_key_uses_sdk_sentinel_and_actual_transport(endpoint: str) -> None:
    """Complete a real SDK chat request over an injected, offline HTTP transport."""
    received: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        received.append(str(request.url))
        assert request.headers["authorization"] == "Bearer datakeel-local-loopback"
        assert json.loads(request.content)["model"] == "custom-local"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "local answer"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 2, "completion_tokens": 2},
            },
        )

    settings = ProviderSettings.model_validate(
        {"openai_api_key": None, "openai_base_url": endpoint}
    )
    with (
        httpx.Client(transport=httpx.MockTransport(respond), trust_env=False) as client,
        model_provider(ConversationCreate(provider="openai"), settings, client) as provider,
    ):
        result = provider.complete(
            ModelRequest(
                model="custom-local",
                messages=[ChatMessage(role="user", content="hello")],
                tools=[],
                segments=[],
                max_output_tokens=20,
            )
        )
    assert result.content == "local answer"
    assert received == [endpoint + "/chat/completions"]


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://api.openai.com/v1",
        "https://localhost.example.com/v1",
        "http://127.0.0.1.example.com/v1",
        "http://192.0.2.1/v1",
        "http://[2001:db8::1]/v1",
        "ftp://localhost/v1",
        "http://localhost@remote.example/v1",
        "http://remote.example@localhost/v1",
        "http://localhost./v1",
        "http://localhost:bad/v1",
        "http://localhost/v1?route=remote",
        "http://localhost\\@example.com/v1",
        "http://localhost:0/v1",
    ],
)
def test_nonlocal_or_ambiguous_endpoint_requires_key(endpoint: str) -> None:
    """Deceptive hostnames and malformed URLs never receive a locally synthesized credential."""
    assert not is_loopback_url(endpoint)
    settings = ProviderSettings.model_validate(
        {"openai_api_key": None, "openai_base_url": endpoint}
    )
    with (
        httpx.Client(trust_env=False) as client,
        pytest.raises(ValidationError, match="No API key"),
        model_provider(
            ConversationCreate(provider="openai"),
            settings,
            client,
        ),
    ):
        pytest.fail("A nonlocal endpoint must not construct a model without credentials")


def test_factory_local_keyless_and_remote_guard_share_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The outer factory does not reject local models before the runtime gets to construct them."""
    monkeypatch.setenv("DATAKEEL_OPENAI_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.delenv("DATAKEEL_OPENAI_API_KEY", raising=False)
    with provider_session(ConversationCreate(provider="openai")) as provider:
        assert provider is not None
    monkeypatch.setenv("DATAKEEL_OPENAI_BASE_URL", "https://fixture.invalid/v1")
    with (
        pytest.raises(ValidationError, match="No API key"),
        provider_session(
            ConversationCreate(provider="openai"),
        ),
    ):
        pytest.fail("Nonlocal construction must fail before making network calls")


@pytest.mark.parametrize("key", ["", "   ", "datakeel-local-loopback"])
def test_remote_blank_or_local_sentinel_key_is_rejected(key: str) -> None:
    """A copied local placeholder cannot become a cloud credential."""
    settings = ProviderSettings.model_validate({"openai_api_key": key})
    with (
        httpx.Client(trust_env=False) as client,
        pytest.raises(ValidationError, match="No API key"),
        model_provider(
            ConversationCreate(provider="openai"),
            settings,
            client,
        ),
    ):
        pytest.fail("Blank credentials must not escape the boundary")


def test_anthropic_loopback_still_requires_key() -> None:
    """The exemption applies only to the OpenAI-compatible provider."""
    settings = ProviderSettings.model_validate(
        {
            "anthropic_api_key": None,
            "anthropic_base_url": "http://localhost:8000",
        }
    )
    with (
        httpx.Client(trust_env=False) as client,
        pytest.raises(ValidationError, match="No API key"),
        model_provider(
            ConversationCreate(provider="anthropic"),
            settings,
            client,
        ),
    ):
        pytest.fail("Anthropic has no local credential exemption")


@pytest.mark.parametrize(
    "endpoint", ["http://127.0.0.1:11434/v1", "http://localhost/v1", "http://[::1]/v1"]
)
def test_local_default_routes_and_zero_billing(
    endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Auto mode and both accounting paths recognize local prices without cloud keys."""
    monkeypatch.setenv("DATAKEEL_OPENAI_BASE_URL", endpoint)
    monkeypatch.delenv("DATAKEEL_OPENAI_API_KEY", raising=False)
    defaults = conversation_defaults()
    assert (defaults.provider, defaults.model, defaults.problem) == ("openai", "auto", None)
    assert load_config().providers["openai"].tiers.simple == "llama3.2"
    for lookup in (price_for, get_price):
        _, price = lookup("my-custom-local:latest")
        assert usage_cost(price, TokenUsage(input_tokens=500, output_tokens=40)) == 0
        assert reservation_cost(price, 500, 40) == 0


def test_local_explicit_tariff_and_remote_unpriced_rejection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Explicit costs apply locally and never authorize an unpriced remote model."""
    monkeypatch.setenv("DATAKEEL_OPENAI_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.setenv(
        "DATAKEEL_LOCAL_MODEL_PRICES",
        json.dumps(
            {
                "custom": {
                    "model": "custom",
                    "provider": "openai",
                    "input": "1",
                    "output": "2",
                    "cache_read": "0",
                    "cache_write": "1",
                    "source": "explicit-local-cost",
                }
            }
        ),
    )
    for lookup in (price_for, get_price):
        assert lookup("custom")[1].output == Decimal(2)
    monkeypatch.setenv("DATAKEEL_OPENAI_BASE_URL", "https://fixture.invalid/v1")
    for lookup in (price_for, get_price):
        with pytest.raises(ValidationError, match="No price"):
            lookup("custom")
        with pytest.raises(ValidationError, match="No price"):
            lookup("llama3.2")


def test_custom_local_routing_accepts_unlisted_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A loopback endpoint route can declare a locally served model absent from cloud tariffs."""
    monkeypatch.setenv("DATAKEEL_OPENAI_BASE_URL", "http://localhost:11434/v1")
    document = load_config().model_dump(mode="json")
    document["endpoints"]["localhost"]["tiers"] = dict.fromkeys(
        ("simple", "multi_step", "high_risk"),
        "custom-local",
    )
    path = tmp_path / "models.yaml"
    path.write_text(yaml.safe_dump(document))
    assert validate_config(path) == []
    assert load_config(path).providers["openai"].tiers.simple == "custom-local"


def test_legacy_loopback_url_and_base_url_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    """Legacy local URLs qualify, but an explicit remote base URL cannot inherit that exemption."""
    monkeypatch.delenv("DATAKEEL_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("DATAKEEL_OPENAI_BASE_URL", raising=False)
    monkeypatch.setenv("DATAKEEL_OPENAI_URL", "http://localhost:11434/v1/chat/completions")
    with provider_session(ConversationCreate(provider="openai")) as provider:
        assert provider is not None
    monkeypatch.setenv("DATAKEEL_OPENAI_BASE_URL", "https://fixture.invalid/v1")
    with (
        pytest.raises(ValidationError, match="No API key"),
        provider_session(ConversationCreate(provider="openai")),
    ):
        pytest.fail("The effective endpoint must be the only exemption boundary")


def test_local_tariff_cannot_validate_a_remote_route(tmp_path: Path) -> None:
    """A contract's explicit zero local tariff cannot authorize cloud billing by model name."""
    document = load_config().model_dump(mode="json")
    document["endpoints"]["remote.example"] = {
        "tiers": dict.fromkeys(("simple", "multi_step", "high_risk"), "llama3.2"),
        "fallbacks": {},
    }
    path = tmp_path / "models.yaml"
    path.write_text(yaml.safe_dump(document))
    assert any(
        "local tariff requires a loopback endpoint" in error for error in validate_config(path)
    )
