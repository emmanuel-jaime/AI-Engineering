"""Cliente asíncrono para Anthropic (Messages API)."""

import logging
from collections.abc import AsyncIterator
from typing import Any

import anthropic
from anthropic import AsyncAnthropic

from clients.base import BaseLLMClient
from schemas import ChatMessage, ErrorType, LLMResponse, MessagesInput, ModelConfig, TokenUsage

logger = logging.getLogger(__name__)


class AnthropicClient(BaseLLMClient):
    provider = "anthropic"
    api_key_env = "ANTHROPIC_API_KEY"
    model_env = "ANTHROPIC_MODEL"
    default_model = "claude-opus-5-5"
    sdk = anthropic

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
        self._client = AsyncAnthropic(api_key=api_key, **self._sdk_options(sdk_options))

    def _request(self, messages: list[ChatMessage], config: ModelConfig) -> dict[str, Any]:
        # Anthropic recibe las instrucciones de sistema en un parámetro aparte, no en `messages`.
        # Si hay varias, se unen en el orden en que aparecen.
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        request: dict[str, Any] = {
            "model": config.model,
            "max_tokens": config.max_tokens,
            "messages": [m.model_dump() for m in messages if m.role != "system"],
        }
        if system:
            request["system"] = system
        # La Messages API actual ya no acepta `temperature` (devuelve 400), así que
        # ModelConfig.temperature solo se aplica en OpenAI.
        logger.debug("Anthropic: se ignora temperature=%s", config.temperature)
        return request

    async def generate(
        self, messages: MessagesInput, config: ModelConfig | None = None
    ) -> LLMResponse:
        msgs, cfg = self._prepare(messages, config)
        try:
            response = await self._client.messages.create(**self._request(msgs, cfg))
        except anthropic.AnthropicError as exc:
            return self._error_response(exc, cfg)

        result = LLMResponse(
            provider=self.provider,
            model=response.model,
            content="".join(block.text for block in response.content if block.type == "text"),
            finish_reason=response.stop_reason,
            usage=TokenUsage(
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
            ),
        )
        if response.stop_reason == "refusal":
            result.error = self._logical_error(ErrorType.REFUSAL)
        return result

    async def stream(
        self, messages: MessagesInput, config: ModelConfig | None = None
    ) -> AsyncIterator[str]:
        msgs, cfg = self._prepare(messages, config)
        emitted = False
        try:
            async with self._client.messages.stream(**self._request(msgs, cfg)) as response_stream:
                async for text in response_stream.text_stream:
                    emitted = True
                    yield text
                try:
                    final = await response_stream.get_final_message()
                except AssertionError:
                    # El SDK no pudo ensamblar un mensaje (el stream terminó sin
                    # message_start). Con `python -O` devuelve None en lugar de fallar.
                    final = None
        except anthropic.AnthropicError as exc:
            yield self._stream_error(self._to_llm_error(exc), emitted)
            return

        if final is None:
            yield self._stream_error(self._logical_error(ErrorType.INCOMPLETE, retryable=True), emitted)
        elif final.stop_reason == "refusal":
            yield self._stream_error(self._logical_error(ErrorType.REFUSAL), emitted)
        elif final.stop_reason is None:
            # El stream se cortó antes de message_delta/message_stop: respuesta incompleta.
            yield self._stream_error(self._logical_error(ErrorType.INCOMPLETE, retryable=True), emitted)

    async def close(self) -> None:
        await self._client.close()
