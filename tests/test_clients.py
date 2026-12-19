"""Tests de los clientes sin red: las respuestas HTTP se simulan con httpx2.MockTransport.

Así se ejercita el SDK real (parseo de JSON, SSE del streaming y excepciones)
sin gastar tokens ni necesitar API keys.
"""

import asyncio
import json
from collections.abc import Callable

import httpx2
import pytest

from clients import AnthropicClient, BaseLLMClient, OpenAIClient
from schemas import ChatMessage, ErrorType, ModelConfig

MESSAGES = [
    ChatMessage(role="system", content="Sé breve."),
    ChatMessage(role="user", content="¿Qué es la entropía?"),
]

Handler = Callable[[httpx2.Request], httpx2.Response]


def make_client(cls: type[BaseLLMClient], handler: Handler) -> BaseLLMClient:
    http_client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    return cls(
        ModelConfig(model="test-model", max_tokens=100),
        api_key="test-key",
        max_retries=0,
        http_client=http_client,
    )


def sse(events: list[tuple[str | None, object]]) -> httpx2.Response:
    body = ""
    for event, data in events:
        if event:
            body += f"event: {event}\n"
        body += f"data: {data if isinstance(data, str) else json.dumps(data)}\n\n"
    return httpx2.Response(200, text=body, headers={"content-type": "text/event-stream"})


async def collect(client: BaseLLMClient) -> str:
    return "".join([chunk async for chunk in client.stream(MESSAGES)])


# --- respuestas simuladas -------------------------------------------------

def openai_completion(request: httpx2.Request) -> httpx2.Response:
    body = json.loads(request.content)
    assert body["messages"][0] == {"role": "system", "content": "Sé breve."}
    assert body["temperature"] == 0.7 and body["max_completion_tokens"] == 100
    return httpx2.Response(200, json={
        "id": "c1", "object": "chat.completion", "created": 0, "model": "test-model",
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": "Medida del desorden."}}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16},
    })


def openai_stream(request: httpx2.Request) -> httpx2.Response:
    def chunk(content: str | None, finish_reason: str | None = None) -> dict:
        return {"id": "c1", "object": "chat.completion.chunk", "created": 0, "model": "test-model",
                "choices": [{"index": 0, "delta": {"content": content}, "finish_reason": finish_reason}]}
    # RUN-002: se agrega el chunk final con finish_reason que envía el protocolo real de
    # OpenAI; sin él, el cliente ahora informa (correctamente) un stream incompleto.
    return sse([(None, chunk("Medida ")), (None, chunk(None)), (None, chunk("del desorden.")),
                (None, chunk(None, "stop")), (None, "[DONE]")])


def anthropic_message(request: httpx2.Request) -> httpx2.Response:
    body = json.loads(request.content)
    assert body["system"] == "Sé breve."
    assert all(m["role"] != "system" for m in body["messages"])
    assert "temperature" not in body
    return httpx2.Response(200, json={
        "id": "m1", "type": "message", "role": "assistant", "model": "test-model",
        "content": [{"type": "text", "text": "Medida del desorden."}],
        "stop_reason": "end_turn", "stop_sequence": None,
        "usage": {"input_tokens": 12, "output_tokens": 4},
    })


def anthropic_events(texts: list[str], stop_reason: str = "end_turn") -> httpx2.Response:
    events: list[tuple[str | None, object]] = [
        ("message_start", {"type": "message_start", "message": {
            "id": "m1", "type": "message", "role": "assistant", "model": "test-model",
            "content": [], "stop_reason": None, "stop_sequence": None,
            "usage": {"input_tokens": 12, "output_tokens": 0}}}),
        ("content_block_start", {"type": "content_block_start", "index": 0,
                                 "content_block": {"type": "text", "text": ""}}),
    ]
    events += [("content_block_delta", {"type": "content_block_delta", "index": 0,
                                        "delta": {"type": "text_delta", "text": t}}) for t in texts]
    events += [
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        ("message_delta", {"type": "message_delta",
                           "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                           "usage": {"output_tokens": 4}}),
        ("message_stop", {"type": "message_stop"}),
    ]
    return sse(events)


def status(code: int, **headers: str) -> Handler:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(code, json={"error": {"type": "error", "message": f"HTTP {code}"}},
                               headers=headers)
    return handler


def connection_refused(request: httpx2.Request) -> httpx2.Response:
    raise httpx2.ConnectError("connection refused", request=request)


# --- tests -----------------------------------------------------------------

def test_openai_generate():
    client = make_client(OpenAIClient, openai_completion)
    response = asyncio.run(client.generate(MESSAGES))
    assert response.ok
    assert response.content == "Medida del desorden."
    assert response.usage.input_tokens == 12 and response.usage.output_tokens == 4


def test_openai_stream_yields_chunks_in_order():
    client = make_client(OpenAIClient, openai_stream)
    assert asyncio.run(collect(client)) == "Medida del desorden."


def test_anthropic_generate_moves_system_prompt():
    client = make_client(AnthropicClient, anthropic_message)
    response = asyncio.run(client.generate(MESSAGES))
    assert response.ok
    assert response.content == "Medida del desorden."
    assert response.finish_reason == "end_turn"


def test_anthropic_stream_yields_chunks_in_order():
    client = make_client(AnthropicClient, lambda r: anthropic_events(["Medida ", "del desorden."]))
    assert asyncio.run(collect(client)) == "Medida del desorden."


def test_anthropic_refusal_is_a_controlled_error():
    client = make_client(AnthropicClient, lambda r: anthropic_events([], stop_reason="refusal"))
    text = asyncio.run(collect(client))
    assert "refusal" in text


@pytest.mark.parametrize("cls", [OpenAIClient, AnthropicClient])
@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        (status(429), ErrorType.RATE_LIMIT),
        (status(401), ErrorType.AUTHENTICATION),
        (status(400), ErrorType.BAD_REQUEST),
        (status(500), ErrorType.SERVER),
        (connection_refused, ErrorType.NETWORK),
    ],
)
def test_errors_do_not_raise(cls, handler, expected):
    client = make_client(cls, handler)

    response = asyncio.run(client.generate(MESSAGES))
    assert not response.ok
    assert response.error.type == expected
    assert response.error.provider == cls.provider

    streamed = asyncio.run(collect(client))
    assert streamed.startswith(f"[ERROR {cls.provider}/{expected}")


def test_sdk_retries_rate_limit_then_succeeds():
    calls = 0

    def flaky(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return status(429, **{"retry-after-ms": "1"})(request)
        return openai_completion(request)

    http_client = httpx2.AsyncClient(transport=httpx2.MockTransport(flaky))
    client = OpenAIClient(ModelConfig(model="test-model", max_tokens=100), "test-key",
                          max_retries=2, http_client=http_client)
    response = asyncio.run(client.generate(MESSAGES))
    assert response.ok and calls == 2


def test_openai_insufficient_quota():
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(429, json={"error": {
            "message": "You exceeded your current quota", "type": "insufficient_quota",
            "code": "insufficient_quota"}})

    response = asyncio.run(make_client(OpenAIClient, handler).generate(MESSAGES))
    assert response.error.type == ErrorType.QUOTA
    assert not response.error.retryable
