# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Construct retry-free vendor chat models over the injected HTTP transport."""

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from functools import cached_property

import httpx
import httpx2
from anthropic import Anthropic
from langchain_anthropic import ChatAnthropic
from langchain_openai import ChatOpenAI
from pydantic import Field, JsonValue

from datakeel.core.agent_models import ConversationCreate
from datakeel.core.errors import ValidationError
from datakeel.core.provider_settings import provider_settings
from datakeel.core.settings import Settings
from datakeel.http.provider_transport import (
    _base_url,
    _openai_parameters,
    _Transport,
    use_openai_cache_key,
)
from datakeel.runtime.chat import ChatProvider


class _AnthropicModel(ChatAnthropic):
    transport: httpx2.Client = Field(exclude=True)

    @cached_property
    def _client(self) -> Anthropic:
        return Anthropic(**self._client_params, http_client=self.transport)


@contextmanager
def model_provider(
    config: ConversationCreate,
    settings: Settings,
    client: httpx.Client,
    request_parameters: Mapping[str, JsonValue] | None = None,
) -> Generator[ChatProvider]:
    """Use the owned HTTP client for all synchronous SDK requests and disable retries."""
    settings = provider_settings(settings)
    key = settings.openai_api_key if config.provider == "openai" else settings.anthropic_api_key
    if key is None:
        msg = f"No API key configured for {config.provider}"
        raise ValidationError(msg)
    parameters = dict(request_parameters or {})
    if parameters and config.provider != "openai":
        msg = "request_parameters require the openai provider"
        raise ValidationError(msg)
    with httpx2.Client(transport=_Transport(client), trust_env=False) as transport:
        options = {
            "model": config.model,
            "api_key": key,
            "base_url": _base_url(config, settings),
            "max_retries": 0,
            "timeout": settings.provider_timeout,
            "cache": False,
        }
        model = (
            ChatOpenAI.model_validate(
                {
                    **options,
                    **_openai_parameters(parameters),
                    "http_client": transport,
                    "http_socket_options": (),
                    "async_client": object(),
                }
            )
            if config.provider == "openai"
            else _AnthropicModel.model_validate({**options, "transport": transport})
        )
        yield ChatProvider(
            model,
            prompt_caching=settings.prompt_caching,
            cache_key=config.provider == "openai" and use_openai_cache_key(config, settings),
        )
