"""Pruebas de regresión de RUN-003: hallazgos N-01 a N-04.

Sin red: el transporte HTTP real queda bloqueado y las respuestas se simulan
con httpx2.MockTransport. Las esperas de reintento del SDK se interceptan para
registrar la demora programada sin dormir. Todos los identificadores son ficticios.
"""

import asyncio
import json
import logging
import time
from email.utils import formatdate

import httpx2
import pytest

from clients import AnthropicClient, BaseLLMClient, OpenAIClient
from schemas import ErrorType, LLMError, ModelConfig, StreamError

PROVIDERS = [OpenAIClient, AnthropicClient]
MESSAGES = [{"role": "user", "content": "prueba"}]
CONFIG = ModelConfig(model="test-model", max_tokens=100)


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    async def blocked(*args, **kwargs):
        pytest.fail("Se intentó usar el transporte HTTP real")

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", blocked)
    for var in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_BASE_URL", "ANTHROPIC_BASE_URL"):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def sleeps(monkeypatch):
    """Registra las esperas que programan los SDK entre reintentos, sin dormir."""
    delays: list[float] = []

    async def fake_sleep(seconds):
        delays.append(seconds)

    for sdk in ("openai", "anthropic"):
        monkeypatch.setattr(f"{sdk}._base_client.anyio.sleep", fake_sleep)
    return delays


def make_client(cls: type[BaseLLMClient], handler, retries: int = 0) -> BaseLLMClient:
    http_client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    return cls(CONFIG, api_key="test-key", max_retries=retries, http_client=http_client,
               base_url="https://test.invalid")


def counting(handler):
    def wrapper(request):
        wrapper.calls += 1
        return handler(request)
    wrapper.calls = 0
    return wrapper


def error_response(status: int, headers=None, err_type="error"):
    return httpx2.Response(status, headers=headers,
                           json={"error": {"type": err_type, "message": "error simulado"}})


def ok_response(cls):
    if cls is OpenAIClient:
        return httpx2.Response(200, json={"id": "c1", "object": "chat.completion", "created": 0,
            "model": "test-model", "choices": [{"index": 0, "finish_reason": "stop",
            "message": {"role": "assistant", "content": "hola", "refusal": None}}]})
    return httpx2.Response(200, json={"id": "m1", "type": "message", "role": "assistant",
        "model": "test-model", "content": [{"type": "text", "text": "hola"}],
        "stop_reason": "end_turn", "stop_sequence": None,
        "usage": {"input_tokens": 2, "output_tokens": 1}})


def sse(body) -> httpx2.Response:
    kwargs = {"content": body} if isinstance(body, bytes) else {"stream": body}
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, **kwargs)


def sse_event(data, name=None) -> bytes:
    return ((f"event: {name}\n" if name else "") + f"data: {json.dumps(data)}\n\n").encode()


def run(coro):
    return asyncio.run(coro)


async def generate_with(cls, handler, retries=0):
    async with make_client(cls, handler, retries) as client:
        return await client.generate(MESSAGES)


async def stream_with(cls, handler):
    async with make_client(cls, handler) as client:
        return [chunk async for chunk in client.stream(MESSAGES)]


# --- N-01: el tope de 60 s vale para todo formato de espera que aceptan los SDK ---

def imf_date(seconds_ahead: float) -> str:
    return formatdate(time.time() + seconds_ahead, usegmt=True)


def asctime_date(seconds_ahead: float) -> str:
    return time.asctime(time.gmtime(time.time() + seconds_ahead))


def rfc850_date(seconds_ahead: float) -> str:
    return time.strftime("%A, %d-%b-%y %H:%M:%S GMT", time.gmtime(time.time() + seconds_ahead))


EXCESSIVE_HINTS = {
    "fecha-imf-90s": lambda: {"retry-after": imf_date(90)},
    "fecha-asctime-90s": lambda: {"retry-after": asctime_date(90)},
    "fecha-rfc850-90s": lambda: {"retry-after": rfc850_date(90)},
    "segundos-inf": lambda: {"retry-after": "inf"},
    "segundos-Infinity": lambda: {"retry-after": "Infinity"},
    "segundos-desborde-1e309": lambda: {"retry-after": "1e309"},
    "ms-inf": lambda: {"retry-after-ms": "inf"},
    "ms-120000": lambda: {"retry-after-ms": "120000"},
    "ms-negativo-con-segundos-90": lambda: {"retry-after-ms": "-1", "retry-after": "90"},
    "ms-nan-con-segundos-90": lambda: {"retry-after-ms": "nan", "retry-after": "90"},
    # El SDK de OpenAI descarta estos `retry-after-ms` atípicos y espera los 90 s de
    # `retry-after`; el de Anthropic toma los milisegundos. El guard debe cortar igual.
    "ms-guion-bajo-con-segundos-90": lambda: {"retry-after-ms": "1_000", "retry-after": "90"},
    "ms-digitos-unicode-con-segundos-90": lambda: [
        (b"retry-after-ms", "１０００".encode()), (b"retry-after", b"90"),
    ],
    "ms-subdesborde-negativo-con-segundos-90": lambda: {"retry-after-ms": "-1e-400", "retry-after": "90"},
    "ms-inf-con-segundos-5": lambda: {"retry-after-ms": "inf", "retry-after": "5"},
}


@pytest.mark.parametrize("cls", PROVIDERS)
@pytest.mark.parametrize("hint", EXCESSIVE_HINTS.values(), ids=EXCESSIVE_HINTS.keys())
def test_n01_excessive_retry_hint_is_not_retried(cls, hint, sleeps):
    headers = hint()
    handler = counting(lambda r: error_response(429, headers))
    result = run(generate_with(cls, handler, retries=2))
    assert handler.calls == 1 and sleeps == []
    assert result.error.type == ErrorType.RATE_LIMIT and result.error.retries == 0


@pytest.mark.parametrize("cls", PROVIDERS)
def test_n01_asctime_wait_is_reported_to_caller(cls, sleeps):
    headers = {"retry-after": asctime_date(90)}
    result = run(generate_with(cls, lambda r: error_response(429, headers), retries=2))
    assert 80 < result.error.retry_after <= 91
    assert "El proveedor pide esperar" in result.error.message


ACCEPTED_HINTS = {
    # (encabezados, demora máxima esperada en la espera programada)
    "segundos-30": (lambda: {"retry-after": "30"}, 30),
    "segundos-60-limite": (lambda: {"retry-after": "60"}, 60),
    "fecha-asctime-30s": (lambda: {"retry-after": asctime_date(30)}, 31),
    # Cabeceras coherentes entre sí: el guard no corta de más.
    "ms-500-con-segundos-1": (lambda: {"retry-after-ms": "500", "retry-after": "1"}, 1),
}


@pytest.mark.parametrize("cls", PROVIDERS)
@pytest.mark.parametrize(("hint", "max_delay"), ACCEPTED_HINTS.values(), ids=ACCEPTED_HINTS.keys())
def test_n01_hint_within_cap_is_honored(cls, hint, max_delay, sleeps):
    headers = hint()

    def flaky(request):
        return error_response(429, headers) if handler.calls == 1 else ok_response(cls)
    handler = counting(flaky)
    result = run(generate_with(cls, handler, retries=1))
    assert result.ok and handler.calls == 2
    assert len(sleeps) == 1 and 0 < sleeps[0] <= max_delay


INVALID_HINTS = {
    "sin-encabezado": {},
    "segundos-nan": {"retry-after": "nan"},
    "segundos-negativo": {"retry-after": "-5"},
    "texto-invalido": {"retry-after": "pronto"},
}


@pytest.mark.parametrize("cls", PROVIDERS)
@pytest.mark.parametrize("headers", INVALID_HINTS.values(), ids=INVALID_HINTS.keys())
def test_n01_without_valid_hint_sdk_backoff_is_preserved(cls, headers, sleeps):
    # Sin indicación válida se reintenta con el backoff exponencial del SDK, y se
    # respeta el límite de intentos: max_retries=2 => 3 solicitudes en total.
    handler = counting(lambda r: error_response(429, headers))
    result = run(generate_with(cls, handler, retries=2))
    assert handler.calls == 3 and len(sleeps) == 2
    assert all(0 < delay <= 60 for delay in sleeps)
    assert result.error.type == ErrorType.RATE_LIMIT and result.error.retries == 2


# --- N-02: stream de Anthropic que termina sin message_start -------------------

class RecordingStream(httpx2.AsyncByteStream):
    """Cuerpo SSE que emite `chunks` (y opcionalmente queda esperando); registra el cierre."""

    def __init__(self, chunks=(), hang=False):
        self.chunks = chunks
        self.hang = hang
        self.closed = False
        self.waiting = asyncio.Event()

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk
        if self.hang:
            self.waiting.set()
            await asyncio.Event().wait()

    async def aclose(self):
        self.closed = True


@pytest.mark.parametrize("cls", PROVIDERS)
def test_n02_empty_sse_body_is_incomplete_stream_error(cls):
    chunks = run(stream_with(cls, lambda r: sse(b"")))
    assert len(chunks) == 1 and isinstance(chunks[0], StreamError)
    assert chunks[0].error.type == ErrorType.INCOMPLETE and chunks[0].error.retryable
    assert chunks[0] == chunks[0].error.as_text()  # sin prefijo: no se emitió texto


def test_n02_anthropic_stream_without_message_start_is_incomplete():
    body = sse_event({"type": "ping"}, "ping")
    chunks = run(stream_with(AnthropicClient, lambda r: sse(body)))
    assert len(chunks) == 1 and isinstance(chunks[0], StreamError)
    assert chunks[0].error.type == ErrorType.INCOMPLETE


def test_n02_anthropic_empty_stream_closes_response():
    body = RecordingStream()
    chunks = run(stream_with(AnthropicClient, lambda r: sse(body)))
    assert isinstance(chunks[-1], StreamError) and body.closed


def test_n02_anthropic_cancellation_before_message_start_propagates_and_closes():
    async def scenario():
        body = RecordingStream(hang=True)
        async with make_client(AnthropicClient, lambda r: sse(body)) as client:
            task = asyncio.create_task(anext(client.stream(MESSAGES)))
            await asyncio.wait_for(body.waiting.wait(), 2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert body.closed

    run(scenario())


# --- N-03: request IDs con forma de credencial ---------------------------------

def request_id_header(cls) -> str:
    return "x-request-id" if cls is OpenAIClient else "request-id"


def project_logs(caplog) -> str:
    return " ".join(r.getMessage() for r in caplog.records if r.name.startswith("clients"))


# Marcadores ficticios con la gramática de una credencial, no claves reales.
CREDENTIAL_LIKE_IDS = [
    "sk-FAKE_TEST_ONLY_0000",
    "sk-ant-FAKE_TEST_ONLY",
    "sk_FAKE_TEST_ONLY",
    "sess-FAKE_TEST_ONLY",
    "ghp_FAKE_TEST_ONLY",
    "xoxb-FAKE-TEST-ONLY",
    "FAKE_api_key_TEST",
    "FAKE-secret-TEST",
    "FAKE_token_TEST",
]


@pytest.mark.parametrize("cls", PROVIDERS)
@pytest.mark.parametrize("marker", CREDENTIAL_LIKE_IDS)
def test_n03_credential_shaped_request_id_is_omitted(cls, marker, caplog):
    caplog.set_level(logging.WARNING)
    handler = lambda r: error_response(400, {request_id_header(cls): marker}, "invalid_request_error")
    result = run(generate_with(cls, handler))
    assert result.error.type == ErrorType.BAD_REQUEST
    assert result.error.request_id is None
    assert marker not in result.error.model_dump_json()
    assert marker not in project_logs(caplog)


VALID_IDS = ["req_test_0123456789abcdef", "req_011CFakeTestValue", "0f8fad5b-d9cb-469f-a165-70867728950e"]


@pytest.mark.parametrize("cls", PROVIDERS)
@pytest.mark.parametrize("request_id", VALID_IDS)
def test_n03_valid_request_id_is_kept_in_error_and_log(cls, request_id, caplog):
    caplog.set_level(logging.WARNING)
    handler = lambda r: error_response(400, {request_id_header(cls): request_id}, "invalid_request_error")
    result = run(generate_with(cls, handler))
    assert result.error.request_id == request_id
    assert f"request_id={request_id}" in project_logs(caplog)


def test_n03_log_applies_same_filter_to_any_error(caplog):
    caplog.set_level(logging.WARNING)
    client = OpenAIClient(CONFIG, api_key="test-key")
    marker = "sk-FAKE_TEST_ONLY_LOG"
    error = LLMError(type=ErrorType.UNKNOWN, message="x", provider="openai", request_id=marker)
    client._log(error)
    assert marker not in project_logs(caplog) and "request_id=None" in project_logs(caplog)
    run(client.close())


@pytest.mark.parametrize(("value", "expected"), [
    ("req_ok_1", "req_ok_1"), ("sk-FAKE", None), ("con espacio", None), ("x" * 129, None), (None, None), (123, None),
])
def test_n03_sanitize_request_id(value, expected):
    from clients.base import _sanitize_request_id  # función nueva de RUN-003

    assert _sanitize_request_id(value) == expected


# --- N-04: respuesta OpenAI con choices[0].message nulo ------------------------

def test_n04_openai_null_message_is_invalid_response():
    body = {"id": "c1", "object": "chat.completion", "created": 0, "model": "test-model",
            "choices": [{"index": 0, "finish_reason": "stop", "message": None}],
            "usage": {"prompt_tokens": 2, "completion_tokens": 0, "total_tokens": 2}}
    result = run(generate_with(OpenAIClient, lambda r: httpx2.Response(200, json=body)))
    assert not result.ok
    assert result.error.type == ErrorType.INVALID_RESPONSE and not result.error.retryable
    assert result.provider == "openai" and result.usage.input_tokens == 2
