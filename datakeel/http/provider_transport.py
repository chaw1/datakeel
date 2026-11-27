# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Bridge HTTP clients and resolve provider endpoints without model frameworks."""

from collections.abc import Iterator, Mapping

import httpx
import httpx2
from pydantic import JsonValue

from datakeel.core.agent_models import ConversationCreate
from datakeel.core.errors import ValidationError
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
