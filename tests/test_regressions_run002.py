"""Pruebas de regresión de RUN-002: una o más por cada hallazgo corregido de RUN-001.

Sin red: el transporte HTTP real queda bloqueado y las respuestas se simulan
con httpx2.MockTransport. Los reintentos usan `retry-after-ms: 1` para no dormir.
"""

import asyncio
import json
import logging
import math
from contextlib import aclosing

import httpx2
import pytest
from pydantic import ValidationError

import main
from clients import AnthropicClient, BaseLLMClient, OpenAIClient
from manager import AsyncLLMManager, ConfigurationError
from schemas import ErrorType, ModelConfig, StreamError

PROVIDERS = [OpenAIClient, AnthropicClient]
MESSAGES = [{"role": "user", "content": "prueba"}]
CONFIG = ModelConfig(model="test-model", max_tokens=100)
FAST_RETRY = {"retry-after-ms": "1"}
ENV_VARS = ["LLM_PROVIDER", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_MODEL", "ANTHROPIC_MODEL",
            "LLM_TEMPERATURE", "LLM_MAX_TOKENS", "LLM_MAX_RETRIES", "LLM_TIMEOUT",
            "OPENAI_BASE_URL", "ANTHROPIC_BASE_URL"]


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    async def blocked(*args, **kwargs):
        pytest.fail("Se intentó usar el transporte HTTP real")

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", blocked)
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)


def make_client(cls: type[BaseLLMClient], handler, retries: int = 0) -> BaseLLMClient:
    http_client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    return cls(CONFIG, api_key="test-key", max_retries=retries, http_client=http_client,
               base_url="https://test.invalid")


def counting(handler):
    """Envuelve un handler y cuenta cuántas solicitudes HTTP recibió."""
    def wrapper(request):
        wrapper.calls += 1
        return handler(request)
    wrapper.calls = 0
    return wrapper


def error_response(status: int, headers=None, message="error simulado", err_type="error", code=None):
    return httpx2.Response(status, headers=headers,
                           json={"error": {"type": err_type, "message": message, "code": code}})


def ok_response(cls, *, refusal=False, finish_reason="stop", empty=False):
    if cls is OpenAIClient:
        choices = [] if empty else [{"index": 0, "finish_reason": finish_reason, "message": {
            "role": "assistant", "content": None if refusal else "hola",
            "refusal": "no puedo ayudar con eso" if refusal else None}}]
        return httpx2.Response(200, json={"id": "c1", "object": "chat.completion", "created": 0,
            "model": "test-model", "choices": choices,
            "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3}})
    return httpx2.Response(200, json={"id": "m1", "type": "message", "role": "assistant",
        "model": "test-model", "content": [{"type": "text", "text": "hola"}],
        "stop_reason": "refusal" if refusal else "end_turn", "stop_sequence": None,
        "usage": {"input_tokens": 2, "output_tokens": 1}})


# --- SSE ----------------------------------------------------------------------

def sse_event(data, name=None) -> bytes:
    payload = data if isinstance(data, str) else json.dumps(data)
    return ((f"event: {name}\n" if name else "") + f"data: {payload}\n\n").encode()


def openai_chunk(delta, finish_reason=None) -> bytes:
    return sse_event({"id": "c1", "object": "chat.completion.chunk", "created": 0, "model": "test-model",
                      "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}]})


def anthropic_start(text="hola") -> bytes:
    return b"".join([
        sse_event({"type": "message_start", "message": {"id": "m1", "type": "message", "role": "assistant",
                   "model": "test-model", "content": [], "stop_reason": None, "stop_sequence": None,
                   "usage": {"input_tokens": 2, "output_tokens": 0}}}, "message_start"),
        sse_event({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
                  "content_block_start"),
        sse_event({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
                  "content_block_delta"),
    ])


def anthropic_end(stop_reason="end_turn") -> bytes:
    return b"".join([
        sse_event({"type": "content_block_stop", "index": 0}, "content_block_stop"),
        sse_event({"type": "message_delta", "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                   "usage": {"output_tokens": 1}}, "message_delta"),
        sse_event({"type": "message_stop"}, "message_stop"),
    ])


def full_stream(cls) -> bytes:
    if cls is OpenAIClient:
        return openai_chunk({"content": "hola"}) + openai_chunk({}, "stop") + sse_event("[DONE]")
    return anthropic_start() + anthropic_end()


def truncated_stream(cls) -> bytes:
    return openai_chunk({"content": "hola"}) if cls is OpenAIClient else anthropic_start()


def sse(body) -> httpx2.Response:
    kwargs = {"content": body} if isinstance(body, bytes) else {"stream": body}
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, **kwargs)


class HangingStream(httpx2.AsyncByteStream):
    """Envía el primer fragmento y luego queda esperando; registra si la respuesta se cerró."""

    def __init__(self, cls):
        self.first = truncated_stream(cls)
        self.closed = False
        self.waiting = asyncio.Event()

    async def __aiter__(self):
        yield self.first
        self.waiting.set()
        await asyncio.Event().wait()

    async def aclose(self):
        self.closed = True


async def collect(client) -> list[str]:
    return [chunk async for chunk in client.stream(MESSAGES)]


def run(coro):
    return asyncio.run(coro)


async def generate_with(cls, handler, retries=0):
    async with make_client(cls, handler, retries) as client:
        return await client.generate(MESSAGES)


async def stream_with(cls, handler, retries=0):
    async with make_client(cls, handler, retries) as client:
        return await collect(client)


# --- A-01: negativas y streams incompletos -----------------------------------

def test_a01_openai_refusal_in_generate_is_error():
    result = run(generate_with(OpenAIClient, lambda r: ok_response(OpenAIClient, refusal=True)))
    assert not result.ok and result.error.type == ErrorType.REFUSAL


def test_a01_openai_content_filter_in_generate_is_error():
    result = run(generate_with(OpenAIClient, lambda r: ok_response(OpenAIClient, finish_reason="content_filter")))
    assert not result.ok and result.error.type == ErrorType.REFUSAL


def test_a01_openai_refusal_in_stream_is_error():
    body = openai_chunk({"refusal": "no puedo"}) + openai_chunk({}, "stop") + sse_event("[DONE]")
    chunks = run(stream_with(OpenAIClient, lambda r: sse(body)))
    assert isinstance(chunks[-1], StreamError) and chunks[-1].error.type == ErrorType.REFUSAL


@pytest.mark.parametrize("cls", PROVIDERS)
def test_a01_truncated_stream_reports_incomplete(cls):
    chunks = run(stream_with(cls, lambda r: sse(truncated_stream(cls))))
    assert chunks[0] == "hola"
    assert isinstance(chunks[-1], StreamError)
    assert chunks[-1].error.type == ErrorType.INCOMPLETE and chunks[-1].error.retryable
    assert chunks[-1].startswith("\n[ERROR")  # separado del texto ya emitido


def test_a01_openai_done_without_finish_reason_is_incomplete():
    body = openai_chunk({"content": "hola"}) + sse_event("[DONE]")
    chunks = run(stream_with(OpenAIClient, lambda r: sse(body)))
    assert chunks[-1].error.type == ErrorType.INCOMPLETE


@pytest.mark.parametrize("cls", PROVIDERS)
def test_a01_complete_stream_has_no_error(cls):
    chunks = run(stream_with(cls, lambda r: sse(full_stream(cls))))
    assert chunks == ["hola"] and not any(isinstance(c, StreamError) for c in chunks)


# --- A-02: cierre temprano del stream ----------------------------------------

@pytest.mark.parametrize("cls", PROVIDERS)
def test_a02_aclose_releases_http_response(cls):
    async def scenario():
        body = HangingStream(cls)
        async with make_client(cls, lambda r: sse(body)) as client:
            async with aclosing(client.stream(MESSAGES)) as stream:
                assert await anext(stream) == "hola"
            assert body.closed

    run(scenario())


@pytest.mark.parametrize("cls", PROVIDERS)
def test_a02_break_with_aclosing_releases_http_response(cls):
    async def scenario():
        body = HangingStream(cls)
        async with make_client(cls, lambda r: sse(body)) as client:
            async with aclosing(client.stream(MESSAGES)) as stream:
                async for _ in stream:
                    break
            assert body.closed

    run(scenario())


# --- A-03: validación de robustez, Retry-After acotado y deadline ------------

@pytest.mark.parametrize("cls", PROVIDERS)
@pytest.mark.parametrize("kwargs", [{"max_retries": -1}, {"max_retries": 11}, {"timeout": 0},
                                    {"timeout": -1}, {"timeout": math.nan}, {"timeout": math.inf},
                                    {"timeout": 601}])
def test_a03_client_rejects_invalid_options(cls, kwargs):
    with pytest.raises(ValidationError):
        cls(CONFIG, api_key="test-key", **kwargs)


@pytest.mark.parametrize("cls", PROVIDERS)
@pytest.mark.parametrize(("var", "value"), [("LLM_MAX_RETRIES", "-1"), ("LLM_MAX_RETRIES", "abc"),
                                            ("LLM_MAX_RETRIES", "2.5"), ("LLM_TIMEOUT", "nan"),
                                            ("LLM_TIMEOUT", "inf"), ("LLM_TIMEOUT", "0")])
def test_a03_manager_normalizes_invalid_options(monkeypatch, cls, var, value):
    monkeypatch.setenv("LLM_PROVIDER", cls.provider)
    monkeypatch.setenv(cls.api_key_env, "test-key")
    monkeypatch.setenv(var, value)
    with pytest.raises(ConfigurationError):
        AsyncLLMManager().get_client()


@pytest.mark.parametrize("cls", PROVIDERS)
def test_a03_long_retry_after_is_not_retried(cls):
    handler = counting(lambda r: error_response(429, {"retry-after": "3600"}))
    result = run(generate_with(cls, handler, retries=2))
    assert handler.calls == 1
    assert result.error.type == ErrorType.RATE_LIMIT and result.error.retryable
    assert result.error.retry_after == 3600 and "3600 s" in result.error.message


@pytest.mark.parametrize("cls", PROVIDERS)
def test_a03_short_retry_after_is_still_retried(cls):
    def flaky(request):
        return error_response(429, FAST_RETRY) if handler.calls == 1 else ok_response(cls)
    handler = counting(flaky)
    result = run(generate_with(cls, handler, retries=2))
    assert result.ok and handler.calls == 2


@pytest.mark.parametrize("cls", PROVIDERS)
def test_a03_caller_deadline_bounds_stream_and_closes_response(cls):
    """El deadline total se aplica con asyncio.timeout(); la cancelación cierra la respuesta."""
    async def scenario():
        body = HangingStream(cls)
        async with make_client(cls, lambda r: sse(body)) as client:
            with pytest.raises(TimeoutError):
                async with asyncio.timeout(0.2):
                    async with aclosing(client.stream(MESSAGES)) as stream:
                        async for _ in stream:
                            pass
            assert body.closed

    run(scenario())


# --- A-04: cuota permanente sin reintentos -----------------------------------

@pytest.mark.parametrize("code", ["insufficient_quota", "credit_balance_exhausted",
                                  "organization_spend_limit_exceeded", "project_spend_limit_exceeded",
                                  "api_key_spend_limit_exceeded", "organization_usage_limit_exceeded"])
def test_a04_openai_permanent_quota_is_not_retried(code):
    handler = counting(lambda r: error_response(429, FAST_RETRY, err_type="insufficient_quota", code=code))
    result = run(generate_with(OpenAIClient, handler, retries=2))
    assert handler.calls == 1
    assert result.error.type == ErrorType.QUOTA and not result.error.retryable


def test_a04_anthropic_billing_error_is_quota_without_retry():
    handler = counting(lambda r: error_response(402, err_type="billing_error"))
    result = run(generate_with(AnthropicClient, handler, retries=2))
    assert handler.calls == 1 and result.error.type == ErrorType.QUOTA


@pytest.mark.parametrize("cls", PROVIDERS)
def test_a04_transient_rate_limit_is_still_retried(cls):
    handler = counting(lambda r: error_response(429, FAST_RETRY, err_type="rate_limit_error"))
    result = run(generate_with(cls, handler, retries=2))
    assert handler.calls == 3 and result.error.type == ErrorType.RATE_LIMIT


# --- A-05: sin datos del proveedor en errores ni logs -------------------------

SECRET = "SYNTHETIC_SECRET_sk-test-1234 user@example.com"


@pytest.mark.parametrize("cls", PROVIDERS)
@pytest.mark.parametrize("status", [400, 404, 422, 500, 429])
def test_a05_provider_message_not_exposed(cls, status, caplog):
    with caplog.at_level(logging.DEBUG, logger="clients"):
        result = run(generate_with(cls, lambda r: error_response(status, message=SECRET)))
    exposed = result.error.as_text() + result.error.model_dump_json()
    client_logs = " ".join(r.getMessage() for r in caplog.records if r.name.startswith("clients"))
    assert "SYNTHETIC_SECRET" not in exposed and "SYNTHETIC_SECRET" not in client_logs
    assert "example.com" not in exposed and "example.com" not in client_logs


@pytest.mark.parametrize("cls", PROVIDERS)
def test_a05_stream_error_event_not_exposed(cls):
    if cls is OpenAIClient:
        error_event = sse_event({"error": {"type": "server_error", "message": SECRET}})
    else:
        error_event = sse_event({"type": "error", "error": {"type": "api_error", "message": SECRET}}, "error")
    chunks = run(stream_with(cls, lambda r: sse(truncated_stream(cls) + error_event)))
    assert "SYNTHETIC_SECRET" not in "".join(chunks)


# --- M-01: 408, 409 y errores SSE de sobrecarga --------------------------------

@pytest.mark.parametrize("cls", PROVIDERS)
@pytest.mark.parametrize(("status", "expected"), [(408, ErrorType.TIMEOUT), (409, "conflict")])
def test_m01_transient_statuses_are_retryable(cls, status, expected):
    result = run(generate_with(cls, lambda r: error_response(status)))
    assert result.error.type == expected and result.error.retryable


@pytest.mark.parametrize("cls", PROVIDERS)
def test_m01_sse_overload_is_server_error_without_http_200(cls):
    if cls is OpenAIClient:
        error_event = sse_event({"error": {"type": "service_unavailable_error", "code": "server_is_overloaded",
                                           "message": "overloaded"}})
    else:
        error_event = sse_event({"type": "error", "error": {"type": "overloaded_error", "message": "overloaded"}},
                                "error")
    chunks = run(stream_with(cls, lambda r: sse(truncated_stream(cls) + error_event)))
    error = chunks[-1].error
    assert error.type == ErrorType.SERVER and error.retryable and error.status_code is None
    assert "HTTP 200" not in chunks[-1]


# --- M-02: código de salida de la CLI ------------------------------------------

def run_cli(monkeypatch, handler) -> int:
    client = make_client(OpenAIClient, handler)
    monkeypatch.setattr(main, "load_dotenv", lambda: None)
    monkeypatch.setattr(AsyncLLMManager, "get_client", lambda self: client)
    return run(main.main("openai"))


def test_m02_cli_fails_if_only_stream_fails(monkeypatch):
    def handler(request):
        return error_response(503) if json.loads(request.content).get("stream") else ok_response(OpenAIClient)
    assert run_cli(monkeypatch, handler) != 0


def test_m02_cli_succeeds_if_both_modes_succeed(monkeypatch):
    def handler(request):
        if json.loads(request.content).get("stream"):
            return sse(full_stream(OpenAIClient))
        return ok_response(OpenAIClient)
    assert run_cli(monkeypatch, handler) == 0


# --- M-03: respuesta 200 anómala -------------------------------------------------

def test_m03_openai_empty_choices_is_controlled():
    result = run(generate_with(OpenAIClient, lambda r: ok_response(OpenAIClient, empty=True)))
    assert not result.ok and result.error.type == ErrorType.INVALID_RESPONSE


# --- M-04: reintentos reales en el mensaje ---------------------------------------

@pytest.mark.parametrize("cls", PROVIDERS)
def test_m04_no_retry_reported_when_server_forbids_it(cls):
    handler = counting(lambda r: error_response(429, {"x-should-retry": "false"}))
    result = run(generate_with(cls, handler, retries=2))
    assert handler.calls == 1 and result.error.retries == 0
    assert "reintento" not in result.error.message


@pytest.mark.parametrize("cls", PROVIDERS)
def test_m04_actual_retries_are_reported(cls):
    handler = counting(lambda r: error_response(503, FAST_RETRY))
    result = run(generate_with(cls, handler, retries=2))
    assert handler.calls == 3 and result.error.retries == 2
    assert "tras 2 reintentos" in result.error.message


# --- M-08: configuración inmutable ----------------------------------------------

def test_m08_model_config_rejects_assignment():
    config = ModelConfig(model="m")
    with pytest.raises(ValidationError):
        config.temperature = 5
