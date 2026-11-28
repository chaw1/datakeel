# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Translate typed model boundaries without changing prompt or usage accounting."""

from collections.abc import Callable, Sequence

from anthropic import AnthropicError
from anthropic import APIStatusError as AnthropicStatusError
from anthropic import APITimeoutError as AnthropicTimeoutError
from langchain_anthropic import ChatAnthropic
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.messages.ai import InputTokenDetails, UsageMetadata
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from langchain_openai import ChatOpenAI
from openai import APIStatusError as OpenAIStatusError
from openai import APITimeoutError as OpenAITimeoutError
from openai import OpenAIError
from pydantic import JsonValue, PrivateAttr

from datakeel.core.agent_models import ChatMessage, ModelRequest, ModelResponse, Provider, ToolCall
from datakeel.core.errors import ProviderError, ValidationError
from datakeel.core.harness_models import TokenUsage
from datakeel.http.provider_transport import prompt_cache_key, stable_messages
from datakeel.http.vision_blocks import message_content
from datakeel.runtime.prompt_cache import cached_system, native_tools
from datakeel.runtime.tracing import tracing_disabled


def _message(message: ChatMessage) -> BaseMessage:
    if message.role == "assistant":
        return AIMessage(
            content=message.content,
            name=message.name,
            tool_calls=[
                {"id": call.id, "name": call.name, "args": call.arguments.root, "type": "tool_call"}
                for call in message.tool_calls
            ],
        )
    if message.role == "tool":
        return ToolMessage(
            content=message.content, tool_call_id=message.tool_call_id or "", name=message.name
        )
    kind = SystemMessage if message.role == "system" else HumanMessage
    return kind(content=message_content(message), name=message.name)


def _response(message: AIMessage) -> ModelResponse:
    if message.invalid_tool_calls:
        msg = "Provider returned invalid tool arguments"
        raise ValidationError(msg)
    usage = message.usage_metadata
    known = usage is not None and message.response_metadata.get("usage", {}) is not None
    details = (
        usage.get("input_token_details", InputTokenDetails()) if usage else InputTokenDetails()
    )
    return ModelResponse(
        content=message.text,
        tool_calls=[
            ToolCall.model_validate(
                {"id": call["id"], "name": call["name"], "arguments": call["args"]}
            )
            for call in message.tool_calls
        ],
        usage=TokenUsage.model_validate(
            {
                "input_tokens": usage["input_tokens"],
                "output_tokens": usage["output_tokens"],
                "cache_read_tokens": details.get("cache_read", 0),
                "cache_write_tokens": details.get("cache_creation", 0),
            },
            strict=True,
        )
        if known and usage
        else TokenUsage(),
        usage_known=known,
        stop_reason=message.response_metadata.get("finish_reason")
        or message.response_metadata.get("stop_reason")
        or "stop",
    )


class ScriptedChatModel(BaseChatModel):
    """Wrap the existing mutable fixture queue without changing its typed request."""

    _provider: Provider = PrivateAttr()
    _request: ModelRequest | None = PrivateAttr()

    def __init__(self, provider: Provider, request: ModelRequest | None = None) -> None:
        """Retain the original fake or demo provider for deterministic accounting."""
        super().__init__(cache=False)
        self._provider = provider
        self._request = request

    @property
    def _llm_type(self) -> str:
        return "datakeel-scripted"

    def bind_tools(
        self, tools: Sequence[object], *, tool_choice: str | None = None, **kwargs: object
    ) -> Runnable[LanguageModelInput, AIMessage]:
        """Bind tool declarations locally; no vendor tool binder is involved."""
        return self.bind(tools=list(tools), tool_choice=tool_choice, **kwargs)

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: object,
    ) -> ChatResult:
        del messages, stop, run_manager, kwargs
        if self._request is None:
            msg = "Scripted model requires an ephemeral typed request"
            raise ValidationError(msg)
        result = self._provider.complete(self._request)
        message = AIMessage(
            content=result.content,
            tool_calls=[
                {"id": call.id, "name": call.name, "args": call.arguments.root, "type": "tool_call"}
                for call in result.tool_calls
            ],
            response_metadata={"finish_reason": result.stop_reason},
            usage_metadata=UsageMetadata(
                input_tokens=result.usage.input_tokens,
                output_tokens=result.usage.output_tokens,
                total_tokens=result.usage.input_tokens + result.usage.output_tokens,
                input_token_details=InputTokenDetails(
                    cache_read=result.usage.cache_read_tokens,
                    cache_creation=result.usage.cache_write_tokens,
                ),
            )
            if result.usage_known
            else None,
        )
        return ChatResult(generations=[ChatGeneration(message=message)])


def _invoke(
    model: BaseChatModel,
    request: ModelRequest,
    on_text_delta: Callable[[str], None] | None = None,
    *,
    prompt_caching: bool = False,
    cache_key: bool = False,
) -> ModelResponse:
    request = stable_messages(request)
    anthropic_cache = prompt_caching and isinstance(model, ChatAnthropic)
    tools = native_tools(request, anthropic_cache=anthropic_cache)
    options: dict[str, JsonValue] = {}
    if request.temperature is not None:
        options["temperature"] = request.temperature
    if request.json_output and isinstance(model, ChatOpenAI):
        # OpenAI-compatible endpoints (DeepSeek, Bailian) then return one JSON object only.
        options["response_format"] = {"type": "json_object"}
    if cache_key and isinstance(model, ChatOpenAI):
        options["prompt_cache_key"] = prompt_cache_key(request)
    with tracing_disabled():
        runnable = model.bind_tools(tools) if tools else model
        bound = runnable.bind(**options) if options else runnable
        messages = [_message(item) for item in request.messages]
        if anthropic_cache:
            messages = cached_system(messages, request)
        callback = None if request.json_output else on_text_delta
        if (request.json_output and isinstance(model, ChatOpenAI)) or (
            isinstance(model, (ChatOpenAI, ChatAnthropic)) and callback is not None
        ):
            return _response(_streamed(bound, messages, request, on_text_delta=callback))
        message = bound.invoke(messages, model=request.model, max_tokens=request.max_output_tokens)
    return _response(message)


def _streamed(
    bound: Runnable[LanguageModelInput, BaseMessage],
    messages: list[BaseMessage],
    request: ModelRequest,
    *,
    on_text_delta: Callable[[str], None] | None = None,
) -> AIMessage:
    """Keep the connection active, emit text, and retain authoritative usage and calls."""
    joined: AIMessageChunk | None = None
    empty = "Provider returned an empty stream"
    try:
        for chunk in bound.stream(
            messages, model=request.model, max_tokens=request.max_output_tokens, stream_usage=True
        ):
            if isinstance(chunk, AIMessageChunk):
                joined = chunk if joined is None else joined + chunk
                if on_text_delta is not None and chunk.text:
                    on_text_delta(chunk.text)
    except AssertionError as error:
        # The SDK's stream state asserts when a stream ends before any completion chunk.
        raise ValueError(empty) from error
    if joined is None:
        raise ValueError(empty)
    return joined


class ChatProvider:
    """Expose a synchronous chat model through Datakeel's provider protocol."""

    parallel_safe: bool = True

    def __init__(
        self, model: BaseChatModel, *, prompt_caching: bool = True, cache_key: bool = False
    ) -> None:
        """Accept an already configured model with explicit transport ownership."""
        self.model = model
        self.prompt_caching, self.cache_key = prompt_caching, cache_key

    def complete(
        self, request: ModelRequest, *, on_text_delta: Callable[[str], None] | None = None
    ) -> ModelResponse:
        """Translate vendor failures without retrying or inventing successful usage."""
        try:
            return _invoke(
                self.model,
                request,
                on_text_delta,
                prompt_caching=self.prompt_caching,
                cache_key=self.cache_key,
            )
        except (OpenAITimeoutError, AnthropicTimeoutError) as error:
            reason = "timeout"
            raise ProviderError(reason) from error
        except (OpenAIStatusError, AnthropicStatusError) as error:
            reason = f"http_{error.status_code}"
            raise ProviderError(reason, status_code=error.status_code) from error
        except (OpenAIError, AnthropicError, ValueError, KeyError, TypeError, IndexError) as error:
            msg = "Model provider request failed or returned invalid data"
            raise ValidationError(msg) from error


def complete(
    provider: Provider, request: ModelRequest, *, on_text_delta: Callable[[str], None] | None = None
) -> ModelResponse:
    """Run every model attempt through a chat model while retaining fixture identity."""
    if isinstance(provider, ChatProvider):
        return provider.complete(request, on_text_delta=on_text_delta)
    return _invoke(ScriptedChatModel(provider, request), request)
