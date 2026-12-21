"""Comprobaciones dirigidas a garantías cambiadas en RUN-002.

No contactan proveedores. Los casos de transporte real solo admiten 127.0.0.1.
Las esperas de reintento se interceptan para registrar el plan sin dormir.
"""

import asyncio
import json
import time
from contextlib import aclosing
from email.utils import formatdate
from unittest.mock import patch

import httpx2
import pytest

from clients import AnthropicClient, OpenAIClient
from schemas import ErrorType, ModelConfig, StreamError


PROVIDERS = [OpenAIClient, AnthropicClient]
CONFIG = ModelConfig(model="audit-model", max_tokens=100)
MESSAGES = [{"role": "user", "content": "prueba local"}]


@pytest.fixture(autouse=True)
def guard_network(monkeypatch):
    original = httpx2.AsyncHTTPTransport.handle_async_request

    async def guarded(self, request):
        assert request.url.host == "127.0.0.1", "Transporte real fuera de loopback"
        return await original(self, request)

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", guarded)
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_BASE_URL", "ANTHROPIC_BASE_URL",
                 "ANTHROPIC_AUTH_TOKEN", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID"):
        monkeypatch.delenv(name, raising=False)


def client_for(cls, handler, retries=0):
    http_client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler), trust_env=False)
    return cls(CONFIG, "audit-fake-key", max_retries=retries, http_client=http_client,
               base_url="https://audit.invalid", timeout=0.25)


def error_response(status, headers=None):
    error_type = "rate_limit_error" if status == 429 else "invalid_request_error"
    return httpx2.Response(status, headers=headers, json={"error": {"type": error_type, "message": "simulado"}})


def sse(body):
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=body)


def event(data, name=None):
    return ((f"event: {name}\n" if name else "") + "data: " + json.dumps(data) + "\n\n").encode()


def first_chunk(cls):
    if cls is OpenAIClient:
        return event({"id": "c1", "object": "chat.completion.chunk", "created": 0, "model": "audit-model",
                      "choices": [{"index": 0, "delta": {"content": "hola"}, "finish_reason": None}]})
    return b"".join([
        event({"type": "message_start", "message": {"id": "m1", "type": "message", "role": "assistant",
              "model": "audit-model", "content": [], "stop_reason": None, "stop_sequence": None,
              "usage": {"input_tokens": 2, "output_tokens": 0}}}, "message_start"),
        event({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
              "content_block_start"),
        event({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "hola"}},
              "content_block_delta"),
    ])


@pytest.mark.parametrize("cls", PROVIDERS)
@pytest.mark.parametrize("form", ["http-date", "obsolete-http-date"])
def test_retry_after_date_respects_60_second_cap(cls, form):
    async def run():
        when = time.time() + 90
        header = formatdate(when, usegmt=True) if form == "http-date" else time.asctime(time.gmtime(when))
        delays = []
        calls = 0

        def handler(request):
            nonlocal calls
            calls += 1
            return error_response(429, {"retry-after": header})

        async def sleep(seconds):
            delays.append(seconds)

        async with client_for(cls, handler, retries=1) as client:
            with patch(f"{cls.provider}._base_client.anyio.sleep", sleep):
                response = await client.generate(MESSAGES)
        print(f"{cls.provider} {form}: intentos={calls} esperas={delays} retry_after={response.error.retry_after}")
        assert response.error.type == ErrorType.RATE_LIMIT
        assert calls == 1 and not delays

    asyncio.run(run())


@pytest.mark.parametrize("raw", ["inf", "1e309"])
def test_anthropic_nonfinite_retry_header_cannot_schedule_unbounded_wait(raw):
    async def run():
        delays = []

        async def sleep(seconds):
            delays.append(seconds)

        async with client_for(AnthropicClient, lambda r: error_response(429, {"retry-after": raw}), retries=1) as client:
            with patch("anthropic._base_client.anyio.sleep", sleep):
                await client.generate(MESSAGES)
        print(f"anthropic {raw}: esperas={delays}")
        assert all(delay <= 60 for delay in delays), delays

    asyncio.run(run())


def test_openai_fallback_from_negative_millisecond_hint_respects_cap():
    async def run():
        delays = []

        async def sleep(seconds):
            delays.append(seconds)

        headers = {"retry-after-ms": "-1", "retry-after": "90"}
        async with client_for(OpenAIClient, lambda r: error_response(429, headers), retries=1) as client:
            with patch("openai._base_client.anyio.sleep", sleep):
                await client.generate(MESSAGES)
        print(f"openai fallback: esperas={delays}")
        assert all(delay <= 60 for delay in delays), delays

    asyncio.run(run())


@pytest.mark.parametrize("cls", PROVIDERS)
def test_empty_sse_body_is_controlled_incomplete(cls):
    async def run():
        async with client_for(cls, lambda r: sse(b"")) as client:
            chunks = [chunk async for chunk in client.stream(MESSAGES)]
        assert len(chunks) == 1 and isinstance(chunks[0], StreamError)
        assert chunks[0].error.type in (ErrorType.INCOMPLETE, ErrorType.INVALID_RESPONSE)

    asyncio.run(run())


@pytest.mark.parametrize("cls", PROVIDERS)
def test_credential_shaped_request_id_cannot_leak(cls, caplog):
    # Cadena sintética con gramática de credencial, deliberadamente corta y ficticia.
    marker = "sk-FAKE_AUDIT_ONLY_MARKER_0123456789"
    header = "x-request-id" if cls is OpenAIClient else "request-id"

    async def run():
        async with client_for(cls, lambda r: error_response(400, {header: marker})) as client:
            return await client.generate(MESSAGES)

    response = asyncio.run(run())
    project_logs = " ".join(record.getMessage() for record in caplog.records if record.name.startswith("clients"))
    print(f"{cls.provider}: marcador en error={marker in response.error.model_dump_json()}, en log={marker in project_logs}")
    assert marker not in response.error.model_dump_json()
    assert marker not in project_logs


@pytest.mark.parametrize("cls", PROVIDERS)
def test_valid_request_id_remains_available_for_diagnostics(cls):
    request_id = "req_audit_example_123"
    header = "x-request-id" if cls is OpenAIClient else "request-id"

    async def run():
        async with client_for(cls, lambda r: error_response(400, {header: request_id})) as client:
            return await client.generate(MESSAGES)

    response = asyncio.run(run())
    assert response.error.type == ErrorType.BAD_REQUEST and response.error.request_id == request_id


def test_openai_null_message_in_success_body_is_controlled():
    body = {"id": "c1", "object": "chat.completion", "created": 0, "model": "audit-model",
            "choices": [{"index": 0, "finish_reason": "stop", "message": None}]}

    async def run():
        async with client_for(OpenAIClient, lambda r: httpx2.Response(200, json=body)) as client:
            result = await client.generate(MESSAGES)
        assert not result.ok and result.error.type == ErrorType.INVALID_RESPONSE

    asyncio.run(run())


@pytest.mark.parametrize("cls", PROVIDERS)
def test_real_loopback_aclose_disconnects_partial_stream(cls):
    async def run():
        disconnected = asyncio.Event()
        server_tasks = set()

        async def serve(reader, writer):
            server_tasks.add(asyncio.current_task())
            try:
                raw = await reader.readuntil(b"\r\n\r\n")
                length = next((int(line.split(b":", 1)[1]) for line in raw.split(b"\r\n")
                               if line.lower().startswith(b"content-length:")), 0)
                if length:
                    await reader.readexactly(length)
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n")
                writer.write(first_chunk(cls))
                await writer.drain()
                try:
                    data = await reader.read()
                    if data == b"":
                        disconnected.set()
                except ConnectionResetError:
                    disconnected.set()
            finally:
                writer.close()
                try:
                    await writer.wait_closed()
                except ConnectionError:
                    pass
                server_tasks.discard(asyncio.current_task())

        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        try:
            address = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
            async with cls(CONFIG, "audit-fake-key", base_url=address, max_retries=0, timeout=2,
                           http_client=httpx2.AsyncClient(trust_env=False)) as client:
                async with aclosing(client.stream(MESSAGES)) as stream:
                    assert await asyncio.wait_for(anext(stream), 3) == "hola"
                # Debe cerrarse la respuesta aun cuando el cliente sigue abierto.
                await asyncio.wait_for(disconnected.wait(), 3)
        finally:
            server.close()
            await server.wait_closed()
            pending = list(server_tasks)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    asyncio.run(run())
