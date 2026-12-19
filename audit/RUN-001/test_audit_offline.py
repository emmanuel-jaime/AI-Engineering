"""RUN-001: pruebas independientes de aceptación, con tráfico HTTP simulado.

Ejecutar desde la raíz con pytest -p no:cacheprovider audit/RUN-001/test_audit_offline.py.
Los fallos documentan comportamiento observado; no se modifica la implementación.
"""

import asyncio
import json
import logging
from contextlib import aclosing
from unittest.mock import patch

import httpx2
import pytest

import main
from clients import AnthropicClient, OpenAIClient
from manager import AsyncLLMManager, ConfigurationError
from schemas import ErrorType, ModelConfig


PROVIDERS = [OpenAIClient, AnthropicClient]
MESSAGES = [{"role": "user", "content": "prueba aislada"}]
CONFIG = ModelConfig(model="test-model", max_tokens=100)


@pytest.fixture(autouse=True)
def prevent_network(monkeypatch):
    async def blocked(*args, **kwargs):
        pytest.fail("Se intentó usar el transporte HTTP real")

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", blocked)
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_BASE_URL", "ANTHROPIC_BASE_URL",
                 "LLM_PROVIDER", "LLM_MAX_RETRIES", "LLM_TIMEOUT", "LLM_TEMPERATURE",
                 "LLM_MAX_TOKENS", "OPENAI_MODEL", "ANTHROPIC_MODEL"):
        monkeypatch.delenv(name, raising=False)


def make_client(cls, handler, retries=0, timeout=60):
    transport = httpx2.MockTransport(handler)
    return cls(CONFIG, api_key="audit-fake-key", http_client=httpx2.AsyncClient(transport=transport),
               max_retries=retries, timeout=timeout, base_url="https://audit.invalid")


def good(cls, *, refusal=False, empty=False):
    if cls is OpenAIClient:
        choices = [] if empty else [{
            "index": 0, "finish_reason": "stop",
            "message": {"role": "assistant", "content": None if refusal else "hola",
                        "refusal": "respuesta rechazada" if refusal else None},
        }]
        return httpx2.Response(200, json={"id": "c1", "object": "chat.completion", "created": 0,
            "model": "test-model", "choices": choices,
            "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3}})
    return httpx2.Response(200, json={"id": "m1", "type": "message", "role": "assistant",
        "model": "test-model", "content": [] if empty else [{"type": "text", "text": "hola"}],
        "stop_reason": "refusal" if refusal else "end_turn", "stop_sequence": None,
        "usage": {"input_tokens": 2, "output_tokens": 1}})


def error_response(code, headers=None, message="error simulado", error_code=None, error_type="error"):
    return httpx2.Response(code, json={"error": {"type": error_type, "message": message,
        "code": error_code}}, headers=headers)


def event(data, name=None):
    return ((f"event: {name}\n" if name else "") + "data: " + json.dumps(data) + "\n\n").encode()


def openai_chunk(delta, finish=None):
    return event({"id": "c1", "object": "chat.completion.chunk", "created": 0, "model": "test-model",
                  "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]})


def stream_prefix(cls):
    if cls is OpenAIClient:
        return openai_chunk({"content": "hola"})
    return b"".join([
        event({"type": "message_start", "message": {"id": "m1", "type": "message", "role": "assistant",
            "model": "test-model", "content": [], "stop_reason": None, "stop_sequence": None,
            "usage": {"input_tokens": 2, "output_tokens": 0}}}, "message_start"),
        event({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
              "content_block_start"),
        event({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "hola"}},
              "content_block_delta"),
    ])


class ProbeStream(httpx2.AsyncByteStream):
    def __init__(self, cls, mode):
        self.cls = cls
        self.mode = mode
        self.closed = False
        self.waiting = asyncio.Event()

    async def __aiter__(self):
        yield stream_prefix(self.cls)
        if self.mode == "timeout":
            raise httpx2.ReadTimeout("mid-stream timeout")
        if self.mode == "network":
            raise httpx2.ReadError("mid-stream read error")
        if self.mode == "error_event":
            if self.cls is AnthropicClient:
                yield event({"type": "error", "error": {"type": "overloaded_error", "message": "overloaded"}}, "error")
            else:
                yield event({"error": {"type": "service_unavailable_error", "code": "server_is_overloaded",
                                       "message": "overloaded"}})
        if self.mode == "wait":
            self.waiting.set()
            await asyncio.Event().wait()

    async def aclose(self):
        self.closed = True


def sse_response(body):
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, stream=body)


@pytest.mark.parametrize("cls", PROVIDERS)
def test_shared_client_concurrent_generate_and_close(cls):
    async def run():
        entered = 0
        ready = asyncio.Event()

        async def handler(request):
            nonlocal entered
            entered += 1
            if entered == 3:
                ready.set()
            await ready.wait()
            return good(cls)

        async with make_client(cls, handler) as client:
            results = await asyncio.wait_for(asyncio.gather(*(client.generate(MESSAGES) for _ in range(3))), 3)
            assert entered == 3 and all(r.ok and r.content == "hola" for r in results)
        assert client._client.is_closed()

    asyncio.run(run())


@pytest.mark.parametrize("cls", PROVIDERS)
def test_cancel_pending_generate(cls):
    async def run():
        entered = asyncio.Event()

        async def handler(request):
            entered.set()
            await asyncio.Event().wait()

        async with make_client(cls, handler, retries=2) as client:
            task = asyncio.create_task(client.generate(MESSAGES))
            await asyncio.wait_for(entered.wait(), 3)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 3)
        assert client._client.is_closed()

    asyncio.run(run())


@pytest.mark.parametrize("cls", PROVIDERS)
@pytest.mark.parametrize("failure", [429, 503, 408, 409, "network", "timeout"])
def test_retry_then_success(cls, failure):
    async def run():
        calls = 0
        sleeps = []

        def handler(request):
            nonlocal calls
            calls += 1
            if calls == 1:
                if failure == "network":
                    raise httpx2.ConnectError("offline", request=request)
                if failure == "timeout":
                    raise httpx2.ReadTimeout("timeout", request=request)
                return error_response(failure)
            return good(cls)

        async def sleep(delay):
            sleeps.append(delay)
            await asyncio.sleep(0)

        async with make_client(cls, handler, retries=2) as client:
            with patch(f"{cls.provider}._base_client.anyio.sleep", sleep):
                result = await client.generate(MESSAGES)
        assert result.ok and calls == 2 and len(sleeps) == 1
        assert 0.375 <= sleeps[0] <= 0.5

    asyncio.run(run())


@pytest.mark.parametrize("cls", PROVIDERS)
def test_exponential_backoff_jitter_attempt_limit(cls):
    async def run():
        calls = 0
        sleeps = []

        def handler(request):
            nonlocal calls
            calls += 1
            return error_response(503)

        async def sleep(delay):
            sleeps.append(delay)
            await asyncio.sleep(0)

        async with make_client(cls, handler, retries=3) as client:
            with patch(f"{cls.provider}._base_client.anyio.sleep", sleep), \
                 patch(f"{cls.provider}._base_client.random", side_effect=[0.0, 0.4, 0.8]):
                result = await client.generate(MESSAGES)
        assert calls == 4 and result.error.type == ErrorType.SERVER
        assert sleeps == pytest.approx([0.5, 0.9, 1.6])

    asyncio.run(run())


@pytest.mark.parametrize("cls", PROVIDERS)
@pytest.mark.parametrize("headers, expected", [({"retry-after": "2"}, 2.0), ({"retry-after-ms": "150"}, 0.15)])
def test_retry_after(cls, headers, expected):
    async def run():
        sleeps = []

        async def sleep(delay):
            sleeps.append(delay)

        async with make_client(cls, lambda r: error_response(429, headers), retries=1) as client:
            with patch(f"{cls.provider}._base_client.anyio.sleep", sleep):
                result = await client.generate(MESSAGES)
        assert result.error.type == ErrorType.RATE_LIMIT and sleeps == pytest.approx([expected])

    asyncio.run(run())


@pytest.mark.parametrize("cls", PROVIDERS)
def test_cancel_backoff(cls):
    async def run():
        calls = 0
        sleeping = asyncio.Event()

        def handler(request):
            nonlocal calls
            calls += 1
            return error_response(429, {"retry-after": "10"})

        async def sleep(delay):
            sleeping.set()
            await asyncio.Event().wait()

        async with make_client(cls, handler, retries=2) as client:
            with patch(f"{cls.provider}._base_client.anyio.sleep", sleep):
                task = asyncio.create_task(client.generate(MESSAGES))
                await asyncio.wait_for(sleeping.wait(), 3)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await asyncio.wait_for(task, 3)
        assert calls == 1

    asyncio.run(run())


@pytest.mark.parametrize("cls", PROVIDERS)
def test_timeout_before_headers_normalized_and_forwarded(cls):
    async def run():
        def handler(request):
            assert request.extensions["timeout"]["read"] == 0.25
            raise httpx2.ReadTimeout("injected transport timeout", request=request)

        async with make_client(cls, handler, timeout=0.25) as client:
            response = await client.generate(MESSAGES)
            chunks = [c async for c in client.stream(MESSAGES)]
        assert response.error.type == ErrorType.TIMEOUT and response.error.retryable
        assert "timeout" in chunks[-1]

    asyncio.run(run())


@pytest.mark.parametrize("cls", PROVIDERS)
@pytest.mark.parametrize("mode, kind", [("timeout", "timeout"), ("network", "network"), ("error_event", "server")])
def test_midstream_failure_is_normalized_and_closed(cls, mode, kind):
    async def run():
        body = ProbeStream(cls, mode)
        calls = 0

        def handler(request):
            nonlocal calls
            calls += 1
            return sse_response(body)

        async with make_client(cls, handler, retries=2) as client:
            chunks = []
            async for chunk in client.stream(MESSAGES):
                chunks.append(chunk)
            assert body.closed
        assert calls == 1 and chunks[0] == "hola"
        assert f"[ERROR {cls.provider}/{kind}" in chunks[-1], chunks

    asyncio.run(run())


@pytest.mark.parametrize("cls", PROVIDERS)
def test_stream_early_aclose_releases_response(cls):
    async def run():
        body = ProbeStream(cls, "wait")
        async with make_client(cls, lambda r: sse_response(body)) as client:
            async with aclosing(client.stream(MESSAGES)) as stream:
                assert await anext(stream) == "hola"
            assert body.closed, "respuesta sigue abierta tras aclose() del generador público"

    asyncio.run(run())


@pytest.mark.parametrize("cls", PROVIDERS)
def test_cancel_stream_while_waiting_for_next_event(cls):
    async def run():
        body = ProbeStream(cls, "wait")
        async with make_client(cls, lambda r: sse_response(body)) as client:
            async with aclosing(client.stream(MESSAGES)) as stream:
                assert await anext(stream) == "hola"
                task = asyncio.create_task(anext(stream))
                await asyncio.wait_for(body.waiting.wait(), 3)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await asyncio.wait_for(task, 3)
            assert body.closed

    asyncio.run(run())


@pytest.mark.parametrize("cls", PROVIDERS)
def test_truncated_stream_is_reported_as_error(cls):
    async def run():
        body = ProbeStream(cls, "truncate")
        async with make_client(cls, lambda r: sse_response(body)) as client:
            chunks = [c async for c in client.stream(MESSAGES)]
            assert body.closed
        assert len(chunks) > 1 and "[ERROR" in chunks[-1], chunks

    asyncio.run(run())


@pytest.mark.parametrize("cls", PROVIDERS)
def test_refusal_generate(cls):
    async def run():
        async with make_client(cls, lambda r: good(cls, refusal=True)) as client:
            result = await client.generate(MESSAGES)
        assert not result.ok and result.error.type == ErrorType.REFUSAL, result

    asyncio.run(run())


def test_openai_refusal_stream():
    async def run():
        body = openai_chunk({"refusal": "respuesta rechazada"}) + openai_chunk({}, "stop") + b"data: [DONE]\n\n"
        async with make_client(OpenAIClient, lambda r: httpx2.Response(200, content=body,
                    headers={"content-type": "text/event-stream"})) as client:
            chunks = [c async for c in client.stream(MESSAGES)]
        assert chunks and "refusal" in chunks[-1], chunks

    asyncio.run(run())


def test_empty_openai_choices_controlled():
    async def run():
        async with make_client(OpenAIClient, lambda r: good(OpenAIClient, empty=True)) as client:
            result = await client.generate(MESSAGES)
        assert not result.ok

    asyncio.run(run())


@pytest.mark.parametrize("cls", PROVIDERS)
@pytest.mark.parametrize("variable,value", [("LLM_MAX_RETRIES", "-1"), ("LLM_TIMEOUT", "0"),
    ("LLM_TIMEOUT", "-1"), ("LLM_TIMEOUT", "nan"), ("LLM_TIMEOUT", "inf")])
def test_manager_rejects_invalid_robustness_config(monkeypatch, cls, variable, value):
    monkeypatch.setenv("LLM_PROVIDER", cls.provider)
    monkeypatch.setenv(cls.api_key_env, "audit-fake-key")
    monkeypatch.setenv(variable, value)

    async def run():
        try:
            client = AsyncLLMManager().get_client()
        except ConfigurationError:
            return
        except Exception as exc:
            pytest.fail(f"Excepción sin normalizar: {type(exc).__name__}: {exc}")
        else:
            async with client:
                pytest.fail(f"Configuración aceptada: {variable}={value}")

    asyncio.run(run())


@pytest.mark.parametrize("cls", PROVIDERS)
@pytest.mark.parametrize("code,expected", [(402, ErrorType.QUOTA), (408, ErrorType.TIMEOUT)])
def test_status_classification(cls, code, expected):
    async def run():
        async with make_client(cls, lambda r: error_response(code)) as client:
            result = await client.generate(MESSAGES)
        assert result.error.type == expected, result.error
        assert result.error.retryable == (code == 408)

    asyncio.run(run())


def test_permanent_quota_does_not_retry():
    async def run():
        calls = 0

        def handler(request):
            nonlocal calls
            calls += 1
            return error_response(429, error_code="insufficient_quota")

        async def sleep(delay):
            pass

        async with make_client(OpenAIClient, handler, retries=2) as client:
            with patch("openai._base_client.anyio.sleep", sleep):
                result = await client.generate(MESSAGES)
        assert result.error.type == ErrorType.QUOTA and not result.error.retryable
        assert calls == 1, f"Cuota permanente produjo {calls} intentos"

    asyncio.run(run())


@pytest.mark.parametrize("cls", PROVIDERS)
def test_retry_message_matches_actual_attempts(cls):
    async def run():
        calls = 0

        def handler(request):
            nonlocal calls
            calls += 1
            return error_response(429, {"x-should-retry": "false"})

        async with make_client(cls, handler, retries=2) as client:
            result = await client.generate(MESSAGES)
        assert calls == 1
        assert "tras 2 reintentos" not in result.error.message, result.error.message

    asyncio.run(run())


@pytest.mark.parametrize("code", ["credit_balance_exhausted", "organization_spend_limit_exceeded",
    "project_spend_limit_exceeded", "api_key_spend_limit_exceeded", "organization_usage_limit_exceeded"])
def test_openai_documented_billing_codes(code):
    async def run():
        async with make_client(OpenAIClient, lambda r: error_response(429, error_code=code,
                    error_type="insufficient_quota")) as client:
            result = await client.generate(MESSAGES)
        assert result.error.type == ErrorType.QUOTA and not result.error.retryable, result.error

    asyncio.run(run())


@pytest.mark.parametrize("cls", PROVIDERS)
def test_per_call_override_and_default_model_request(cls):
    async def run():
        requests = []

        def handler(request):
            requests.append(json.loads(request.content))
            return good(cls)

        async with make_client(cls, handler) as client:
            override = ModelConfig(model=cls.default_model, temperature=0.2, max_tokens=42)
            assert (await client.generate(MESSAGES, override)).ok
            assert (await client.generate(MESSAGES)).ok
        assert requests[0]["model"] == cls.default_model and requests[1]["model"] == "test-model"
        if cls is OpenAIClient:
            assert requests[0]["temperature"] == 0.2 and requests[0]["max_completion_tokens"] == 42
        else:
            assert "temperature" not in requests[0] and requests[0]["max_tokens"] == 42

    asyncio.run(run())


def test_anthropic_long_retry_after_is_bounded():
    async def run():
        sleeps = []
        calls = 0

        def handler(request):
            nonlocal calls
            calls += 1
            return error_response(429, {"retry-after": "3600"})

        async def sleep(delay):
            sleeps.append(delay)

        async with make_client(AnthropicClient, handler, retries=1, timeout=0.25) as client:
            with patch("anthropic._base_client.anyio.sleep", sleep):
                await client.generate(MESSAGES)
        assert calls == 1 or max(sleeps, default=0) <= 120, (calls, sleeps)

    asyncio.run(run())


@pytest.mark.parametrize("cls", PROVIDERS)
def test_error_response_does_not_expose_echoed_secret(cls, caplog):
    marker = "AUDIT_FAKE_SECRET_MARKER"

    async def run():
        async with make_client(cls, lambda r: error_response(400, message=marker)) as client:
            return await client.generate(MESSAGES)

    with caplog.at_level(logging.WARNING):
        result = asyncio.run(run())
    assert marker not in result.error.as_text() and marker not in caplog.text


def test_cli_reports_failure_if_stream_fails(monkeypatch):
    def handler(request):
        if json.loads(request.content).get("stream"):
            return error_response(503)
        return good(OpenAIClient)

    async def run():
        client = make_client(OpenAIClient, handler)
        monkeypatch.setattr(main, "load_dotenv", lambda: None)
        monkeypatch.setattr(AsyncLLMManager, "get_client", lambda self: client)
        return await main.main("openai")

    assert asyncio.run(run()) != 0
