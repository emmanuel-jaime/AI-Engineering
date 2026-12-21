"""Cliente asíncrono para OpenAI (Chat Completions)."""

from collections.abc import AsyncIterator
from typing import Any

import openai
from openai import AsyncOpenAI

from clients.base import BaseLLMClient
from schemas import ChatMessage, ErrorType, LLMResponse, MessagesInput, ModelConfig, TokenUsage

# finish_reason que indica que la respuesta fue bloqueada por el filtro de contenido.
_FILTERED = "content_filter"


class OpenAIClient(BaseLLMClient):
    provider = "openai"
    api_key_env = "OPENAI_API_KEY"
    model_env = "OPENAI_MODEL"
    default_model = "gpt-4o-mini"
    sdk = openai

    def __init__(
        self,
        config: ModelConfig,
        api_key: str | None = None,
        *,
        max_retries: int = 2,
        timeout: float = 60.0,
        **sdk_options: Any,
    ) -> None:
        super().__init__(config, max_retries, timeout)
        self._client = AsyncOpenAI(api_key=api_key, **self._sdk_options(sdk_options))

    def _request(self, messages: list[ChatMessage], config: ModelConfig) -> dict[str, Any]:
        return {
            "model": config.model,
            "messages": [m.model_dump() for m in messages],
            "temperature": config.temperature,
            "max_completion_tokens": config.max_tokens,
        }

    async def generate(
        self, messages: MessagesInput, config: ModelConfig | None = None
    ) -> LLMResponse:
        msgs, cfg = self._prepare(messages, config)
        try:
            completion = await self._client.chat.completions.create(**self._request(msgs, cfg))
        except openai.OpenAIError as exc:
            return self._error_response(exc, cfg)

        usage = completion.usage
        result = LLMResponse(
            provider=self.provider,
            model=completion.model or cfg.model,
            usage=TokenUsage(input_tokens=usage.prompt_tokens, output_tokens=usage.completion_tokens)
            if usage
            else None,
        )
        # Sin elecciones o con una elección sin mensaje no hay nada utilizable.
        if not completion.choices or completion.choices[0].message is None:
            result.error = self._logical_error(ErrorType.INVALID_RESPONSE)
            return result

        choice = completion.choices[0]
        result.content = choice.message.content or ""
        result.finish_reason = choice.finish_reason
        if choice.message.refusal or choice.finish_reason == _FILTERED:
            result.error = self._logical_error(ErrorType.REFUSAL)
        return result

    async def stream(
        self, messages: MessagesInput, config: ModelConfig | None = None
    ) -> AsyncIterator[str]:
        msgs, cfg = self._prepare(messages, config)
        emitted = refused = False
        finish_reason: str | None = None
        try:
            # `async with` cierra la respuesta HTTP también si el consumidor corta
            # el generador antes de tiempo (break, aclose() o cancelación).
            async with await self._client.chat.completions.create(
                **self._request(msgs, cfg), stream=True
            ) as response_stream:
                async for chunk in response_stream:
                    # Algunos chunks no traen choices (p. ej. el de uso) o traen delta vacío.
                    if not chunk.choices:
                        continue
                    choice = chunk.choices[0]
                    refused = refused or bool(choice.delta.refusal)
                    finish_reason = choice.finish_reason or finish_reason
                    if text := choice.delta.content:
                        emitted = True
                        yield text
        except openai.OpenAIError as exc:
            yield self._stream_error(self._to_llm_error(exc), emitted)
            return

        if refused or finish_reason == _FILTERED:
            yield self._stream_error(self._logical_error(ErrorType.REFUSAL), emitted)
        elif finish_reason is None:
            # Sin finish_reason no hay garantía de que la respuesta esté completa.
            yield self._stream_error(self._logical_error(ErrorType.INCOMPLETE, retryable=True), emitted)

    async def close(self) -> None:
        await self._client.close()
