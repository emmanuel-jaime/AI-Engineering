"""Validación independiente con SDK instalados y transporte HTTP simulado."""

import asyncio
import json
import time
from datetime import datetime, timezone

import anyio
import httpx2
import pytest

import main
from clients import AnthropicClient, OpenAIClient
from schemas import ErrorType, LLMError, ModelConfig, StreamError

PROVIDERS = (OpenAIClient, AnthropicClient)
CONFIG = ModelConfig(model="audit-model", max_tokens=32)
MESSAGES = [{"role": "user", "content": "mensaje de prueba"}]


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    async def blocked(*args, **kwargs):
        pytest.fail("La prueba intentó usar el transporte HTTP real")

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", blocked)
    for name in ("OPENAI_API_KEY", "OPENAI_ADMIN_KEY", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID",
                 "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)


def make_client(cls, handler, retries=0):
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(handler), trust_env=False)
    return cls(CONFIG, "audit-fake-key", http_client=http, max_retries=retries,
               base_url="https://audit.invalid", timeout=1)


def rate_limit(headers):
    return httpx2.Response(429, headers=headers, json={"error": {"message": "simulado"}})


@pytest.fixture
def retry_delays(monkeypatch):
    delays = []

    async def record(delay):
        delays.append(delay)

    monkeypatch.setattr(anyio, "sleep", record)
    return delays


@pytest.mark.parametrize("cls", PROVIDERS)
def test_maximum_finite_hint_is_reported_with_nonfinite_candidate(cls, retry_delays):
    headers = {"retry-after-ms": "inf", "retry-after": "91"}

    async def run():
        async with make_client(cls, lambda request: rate_limit(headers), retries=1) as client:
            return await client.generate(MESSAGES)

    result = asyncio.run(run())
    assert retry_delays == []
    assert result.error.type == ErrorType.RATE_LIMIT
    assert result.error.retry_after == 91, "La demora finita quedó fuera del informe"


@pytest.mark.parametrize("year", [2026, 2070])
def test_rfc850_century_uses_sdk_calendar(year, monkeypatch, retry_delays):
    now = datetime(year, 1, 1, tzinfo=timezone.utc).timestamp()
    date = time.strftime("%A, %d-%b-%y %H:%M:%S GMT", time.gmtime(now + 90))
    monkeypatch.setattr(time, "time", lambda: now)
    headers = {"retry-after-ms": "-1", "retry-after": date}
    observed = []

    async def run():
        async with make_client(OpenAIClient, lambda request: rate_limit(headers), retries=1) as client:
            calculate = client._client._calculate_retry_timeout

            def record(*args, **kwargs):
                value = calculate(*args, **kwargs)
                observed.append(value)
                return value

            monkeypatch.setattr(client._client, "_calculate_retry_timeout", record)
            return await client.generate(MESSAGES)

    result = asyncio.run(run())
    assert result.error.type == ErrorType.RATE_LIMIT
    assert observed == retry_delays
    assert all(delay <= 60 for delay in observed), f"Demoras calculadas por el SDK: {observed}"


@pytest.mark.parametrize("cls", PROVIDERS)
def test_cancellation_during_retry_wait_stops_sdk(cls, monkeypatch):
    async def run():
        waiting = asyncio.Event()
        requests = []

        async def sleep(delay):
            waiting.set()
            await asyncio.Event().wait()

        def handler(request):
            requests.append(request.method)
            return rate_limit({"retry-after": "1"})

        monkeypatch.setattr(anyio, "sleep", sleep)
        async with make_client(cls, handler, retries=2) as client:
            task = asyncio.create_task(client.generate(MESSAGES))
            try:
                await asyncio.wait_for(waiting.wait(), timeout=2)
            finally:
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            assert requests == ["POST"]

    asyncio.run(run())


def event(payload, name=None):
    prefix = f"event: {name}\n" if name else ""
    return f"{prefix}data: {json.dumps(payload)}\n\n".encode()


class RecordedBody(httpx2.AsyncByteStream):
    def __init__(self, data):
        self.data = data
        self.closed = False

    async def __aiter__(self):
        yield self.data

    async def aclose(self):
        self.closed = True


@pytest.mark.parametrize("event_type", ["content_block_start", "content_block_delta"])
def test_anthropic_content_before_start_is_controlled_and_closes(event_type):
    block = {"type": event_type, "index": 0}
    if event_type == "content_block_start":
        block["content_block"] = {"type": "text", "text": ""}
    else:
        block["delta"] = {"type": "text_delta", "text": "fragmento"}
    body = RecordedBody(event(block, block["type"]))

    async def run():
        def handler(request):
            return httpx2.Response(200, headers={"content-type": "text/event-stream"}, stream=body)

        async with make_client(AnthropicClient, handler) as client:
            try:
                return [chunk async for chunk in client.stream(MESSAGES)]
            finally:
                assert body.closed

    chunks = asyncio.run(run())
    expected_text = ["fragmento"] if event_type == "content_block_delta" else []
    assert chunks[:-1] == expected_text
    assert isinstance(chunks[-1], StreamError)
    assert chunks[-1].error.type in (ErrorType.INCOMPLETE, ErrorType.INVALID_RESPONSE)


@pytest.mark.parametrize("cls", PROVIDERS)
@pytest.mark.parametrize("request_id", ["req_Audit_52", "req_5ToKen7QA"])
def test_opaque_request_id_is_preserved(cls, request_id, caplog):
    header_name = "x-request-id" if cls is OpenAIClient else "request-id"

    async def run():
        def handler(request):
            return httpx2.Response(400, headers={header_name: request_id},
                                   json={"error": {"message": "simulado"}})

        async with make_client(cls, handler) as client:
            return await client.generate(MESSAGES)

    result = asyncio.run(run())
    assert isinstance(result.error, LLMError)
    assert result.error.request_id == request_id, "Se perdió un identificador opaco de diagnóstico"
    assert any(record.name == "clients.base" and request_id in record.getMessage()
               for record in caplog.records)


def completion(message):
    return {"id": "audit", "object": "chat.completion", "created": 0, "model": CONFIG.model,
            "choices": [{"index": 0, "finish_reason": "stop", "message": message}]}


def test_openai_textless_message_documents_existing_contract():
    message = {"role": "assistant", "content": None, "refusal": None}

    async def run():
        async with make_client(OpenAIClient, lambda request: httpx2.Response(200, json=completion(message))) as client:
            return await client.generate(MESSAGES)

    result = asyncio.run(run())
    assert result.ok and result.content == "" and result.finish_reason == "stop"


def test_demo_generate_and_stream_use_installed_sdk(monkeypatch, capsys):
    requests = []

    def handler(request):
        payload = json.loads(request.content)
        assert payload["messages"][-1]["content"] == "¿Qué es la entropía?"
        requests.append(bool(payload.get("stream")))
        if not requests[-1]:
            data = completion({"role": "assistant", "content": "respuesta normal"})
            return httpx2.Response(200, json=data)
        base = {"id": "audit", "object": "chat.completion.chunk", "created": 0, "model": CONFIG.model}
        chunks = [
            event({**base, "choices": [{"index": 0, "delta": {"content": "dos "}, "finish_reason": None}]}),
            event({**base, "choices": [{"index": 0, "delta": {"content": "fragmentos"}, "finish_reason": None}]}),
            event({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}),
        ]
        return httpx2.Response(200, headers={"content-type": "text/event-stream"},
                               content=b"".join(chunks) + b"data: [DONE]\n\n")

    def load_simulated_dotenv():
        monkeypatch.setenv("LLM_PROVIDER", "openai")

    monkeypatch.setattr(main, "load_dotenv", load_simulated_dotenv)
    monkeypatch.setattr(main.AsyncLLMManager, "get_client", lambda manager: make_client(OpenAIClient, handler))
    assert asyncio.run(main.main(None)) == 0
    assert requests == [False, True]
    output = capsys.readouterr().out
    assert "respuesta normal" in output and "dos fragmentos" in output
