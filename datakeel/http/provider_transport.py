# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Bridge HTTP clients and resolve provider endpoints without model frameworks."""

import hashlib
import json
from collections.abc import Iterator, Mapping
from ipaddress import ip_address
from urllib.parse import urlsplit

import httpx
import httpx2
from pydantic import JsonValue, SecretStr

from datakeel.core.agent_models import ConversationCreate, ModelRequest
from datakeel.core.errors import ValidationError
from datakeel.core.models import JsonDocument
from datakeel.core.provider_settings import ProviderSettings
from datakeel.core.settings import Settings

__all__ = ["_Stream", "_Transport", "_base_url", "_openai_parameters"]


class _Stream(httpx2.SyncByteStream):
    def __init__(self, response: httpx.Response) -> None:
        self.response = response

    def __iter__(self) -> Iterator[bytes]:
        try:
            yield from self.response.iter_bytes()
        except httpx.TimeoutException as error:
            message = "Model transport timeout"
            raise httpx2.ReadTimeout(message) from error

    def close(self) -> None:
        self.response.close()


class _Transport(httpx2.BaseTransport):
    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def handle_request(self, request: httpx2.Request) -> httpx2.Response:
        """Bridge HTTP library generations without interpreting any model protocol."""
        try:
            response = self.client.send(
                self.client.build_request(
                    request.method,
                    str(request.url),
                    headers=request.headers.multi_items(),
                    content=request.read(),
                ),
                stream=True,
            )
        except httpx.TimeoutException as error:
            message = "Model transport timeout"
            raise httpx2.ReadTimeout(message, request=request) from error
        return httpx2.Response(
            response.status_code,
            headers=[
                (name, value)
                for name, value in response.headers.multi_items()
                if name.lower() not in {"content-encoding", "content-length"}
            ],
            stream=_Stream(response),
        )


def _base_url(config: ConversationCreate, settings: Settings) -> str:
    modern = (
        settings.openai_base_url if config.provider == "openai" else settings.anthropic_base_url
    )
    if modern:
        return modern.rstrip("/")
    legacy = settings.openai_url if config.provider == "openai" else settings.anthropic_url
    suffix = "/chat/completions" if config.provider == "openai" else "/v1/messages"
    if not legacy.endswith(suffix):
        msg = "Deprecated provider URL must end with the standard endpoint; use BASE_URL"
        raise ValidationError(msg)
    return legacy.removesuffix(suffix)


def _openai_parameters(parameters: Mapping[str, JsonValue]) -> dict[str, object]:
    # reasoning_effort is a native field; vendor switches such as enable_thinking go in the body.
    options: dict[str, object] = {}
    extra = {key: value for key, value in parameters.items() if key != "reasoning_effort"}
    if "reasoning_effort" in parameters:
        options["reasoning_effort"] = parameters["reasoning_effort"]
    if extra:
        options["extra_body"] = extra
    return options


def stable_messages(request: ModelRequest) -> ModelRequest:
    """Move stable system instructions before volatile segments without reordering history."""
    volatile = {segment.text for segment in request.segments if segment.kind == "volatile"}
    stable = [
        m
        for m in request.messages
        if m.role == "system" and m.content and m.content not in volatile and m.name != "canary"
    ]
    return request.model_copy(
        update={"messages": [*stable, *(m for m in request.messages if m not in stable)]}
    )


def canonical_tools(request: ModelRequest) -> list[JsonDocument]:
    """Sort declarations by name and all object keys, retaining array/schema semantics."""
    return [
        JsonDocument.model_validate_json(json.dumps(tool.model_dump(mode="json"), sort_keys=True))
        for tool in sorted(request.tools, key=lambda tool: tool.name)
    ]


def prompt_cache_key(request: ModelRequest) -> str:
    """Hash the agent identity, stable system prefix and canonical native declarations."""
    volatile = {segment.text for segment in request.segments if segment.kind == "volatile"}
    prefix = [
        m.content
        for m in request.messages
        if m.role == "system" and m.content not in volatile and m.name != "canary"
    ]
    payload = json.dumps(
        [request.agent_name, prefix, [tool.root for tool in canonical_tools(request)]],
        sort_keys=True,
    )
    return "datakeel-" + hashlib.sha256(payload.encode()).hexdigest()[:32]


def use_openai_cache_key(config: ConversationCreate, settings: ProviderSettings) -> bool:
    """Keep unknown body fields away from third-party gateways unless explicitly opted in."""
    endpoint = urlsplit(_base_url(config, settings))
    official = endpoint.scheme == "https" and endpoint.netloc == "api.openai.com"
    return settings.prompt_caching and (settings.openai_prompt_cache_key or official)


def is_loopback_url(url: str) -> bool:
    """Recognize HTTP loopback literals without DNS, credentials or ambiguous URL syntax."""
    try:
        endpoint = urlsplit(url)
        host = endpoint.hostname
        port = endpoint.port
        if (
            endpoint.scheme not in {"http", "https"}
            or not host
            or endpoint.username is not None
            or endpoint.password is not None
            or endpoint.query
            or endpoint.fragment
            or any(character.isspace() for character in url)
            or "\\" in url
        ):
            return False
        if port is not None and port == 0:
            return False
        return host.casefold() == "localhost" or ip_address(host).is_loopback
    except ValueError:
        return False


def local_openai(settings: Settings) -> bool:
    """Use exactly the endpoint the OpenAI transport will call, including legacy URLs."""
    return is_loopback_url(_base_url(ConversationCreate(provider="openai"), settings))


def provider_key(config: ConversationCreate, settings: Settings) -> SecretStr | None:
    """Require a nonblank configured key except for OpenAI-compatible loopback transports."""
    key = settings.openai_api_key if config.provider == "openai" else settings.anthropic_api_key
    if (
        key is not None
        and key.get_secret_value().strip()
        and key.get_secret_value() != "datakeel-local-loopback"
    ):
        return key
    if config.provider == "openai" and local_openai(settings):
        return None
    msg = f"No API key configured for {config.provider}"
    raise ValidationError(msg)
