"""Pruebas de regresión de RUN-004: defectos residuales R-01 a R-03.

Sin red: el transporte HTTP real queda bloqueado y las respuestas se simulan
con httpx2.MockTransport. Las esperas de reintento del SDK se interceptan para
registrar la demora programada sin dormir. Todos los identificadores son ficticios.
"""

import asyncio
import logging
import time
from datetime import datetime, timezone

import httpx2
import pytest

from clients import AnthropicClient, BaseLLMClient, OpenAIClient
from clients.base import _parse_retry_after, _retry_after_hint, _sanitize_request_id
from schemas import ErrorType, ModelConfig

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


async def generate_with(cls, handler, retries=0):
    async with make_client(cls, handler, retries) as client:
        return await client.generate(MESSAGES)


def run(coro):
    return asyncio.run(coro)


# --- R-01: una señal infinita no oculta la espera finita informada ------------

@pytest.mark.parametrize("cls", PROVIDERS)
def test_r01_finite_wait_is_reported_alongside_infinite_hint(cls, sleeps):
    headers = {"retry-after-ms": "inf", "retry-after": "91"}
    handler = counting(lambda r: error_response(429, headers))
    result = run(generate_with(cls, handler, retries=1))
    assert handler.calls == 1 and sleeps == []  # la señal infinita sigue cortando
    assert result.error.type == ErrorType.RATE_LIMIT
    assert result.error.retry_after == 91
    assert "El proveedor pide esperar 91 s." in result.error.message


@pytest.mark.parametrize(("headers", "reported", "hint"), [
    ({"retry-after-ms": "inf", "retry-after": "91"}, 91, float("inf")),
    ({"retry-after": "inf"}, None, float("inf")),
    ({"retry-after-ms": "1500", "retry-after": "90"}, 90, 90),
    ({"retry-after-ms": "-1", "retry-after": "-5"}, None, -0.001),
    ({}, None, None),
])
def test_r01_reported_wait_and_guard_hint_are_chosen_separately(headers, reported, hint):
    assert _parse_retry_after(httpx2.Headers(headers)) == reported
    assert _retry_after_hint(httpx2.Headers(headers)) == hint


# --- R-02: año de dos dígitos de RFC 850 con la ventana móvil de RFC 9110 ------

def frozen_clock(monkeypatch, year: int) -> float:
    now = datetime(year, 1, 1, tzinfo=timezone.utc).timestamp()
    monkeypatch.setattr(time, "time", lambda: now)
    return now


def rfc850_at(timestamp: float) -> str:
    return time.strftime("%A, %d-%b-%y %H:%M:%S GMT", time.gmtime(timestamp))


@pytest.mark.parametrize("cls", PROVIDERS)
@pytest.mark.parametrize("year", [2026, 2070, 2099])
def test_r02_rfc850_wait_over_cap_is_not_retried_in_any_century(cls, year, monkeypatch, sleeps):
    # Con `retry-after-ms` negativo, OpenAI pasa a la fecha y aplica la ventana móvil:
    # en 2070, "01-Jan-70" es 2070 (90 s), no 1970 como lee la biblioteca estándar.
    now = frozen_clock(monkeypatch, year)
    headers = {"retry-after-ms": "-1", "retry-after": rfc850_at(now + 90)}
    handler = counting(lambda r: error_response(429, headers))
    result = run(generate_with(cls, handler, retries=1))
    assert handler.calls == 1 and sleeps == []
    assert result.error.type == ErrorType.RATE_LIMIT and result.error.retry_after == 90


@pytest.mark.parametrize("cls", PROVIDERS)
@pytest.mark.parametrize("year", [2026, 2070])
def test_r02_rfc850_wait_within_cap_is_still_retried(cls, year, monkeypatch, sleeps):
    # Las dos lecturas del año quedan por debajo del tope, así que el guard no corta.
    # En 2070 los SDK leen esta fecha sola como 1970 (ya pasó) y usan su backoff.
    now = frozen_clock(monkeypatch, year)
    headers = {"retry-after": rfc850_at(now + 30)}
    handler = counting(lambda r: error_response(429, headers))
    run(generate_with(cls, handler, retries=1))
    assert handler.calls == 2 and len(sleeps) == 1 and 0 < sleeps[0] <= 30
    if year == 2026:
        assert sleeps == [30]


def test_r02_rfc850_hint_matches_openai_calendar(monkeypatch):
    now = frozen_clock(monkeypatch, 2070)
    headers = httpx2.Headers({"retry-after-ms": "-1", "retry-after": rfc850_at(now + 90)})
    assert _retry_after_hint(headers) == 90


# --- R-03: IDs opacos válidos se conservan; credenciales embebidas no ---------

def request_id_header(cls) -> str:
    return "x-request-id" if cls is OpenAIClient else "request-id"


def project_logs(caplog) -> str:
    return " ".join(r.getMessage() for r in caplog.records if r.name.startswith("clients"))


# IDs ficticios con letras de una palabra del filtro, pero sin formar un segmento.
OPAQUE_IDS = ["req_5ToKen7QA", "req_011CSecretive9Q", "req_PassWd0rdish", "req_xSKy_Fake01", "msg_akia42"]


@pytest.mark.parametrize("cls", PROVIDERS)
@pytest.mark.parametrize("request_id", OPAQUE_IDS)
def test_r03_opaque_request_id_is_kept_in_error_and_log(cls, request_id, caplog):
    caplog.set_level(logging.WARNING)
    handler = lambda r: error_response(400, {request_id_header(cls): request_id}, "invalid_request_error")
    result = run(generate_with(cls, handler))
    assert result.error.request_id == request_id
    assert f"request_id={request_id}" in project_logs(caplog)


# Marcadores ficticios con una credencial pegada a otro texto, no claves reales.
EMBEDDED_CREDENTIALS = [
    "req_sk-FAKE_TEST_ONLY",
    "req_sk-ant-FAKE_TEST",
    "trace-ghp_FAKE_TEST_ONLY",
    "req_FAKE_Bearer_TEST",
    "req_password_FAKE",
    "AKIAFAKETESTONLY0000",
    "req_AKIAFAKETESTONLY0000",
    "req_AIza" + "F" * 35,
]


@pytest.mark.parametrize("cls", PROVIDERS)
@pytest.mark.parametrize("marker", EMBEDDED_CREDENTIALS)
def test_r03_embedded_credential_is_omitted(cls, marker, caplog):
    caplog.set_level(logging.WARNING)
    handler = lambda r: error_response(400, {request_id_header(cls): marker}, "invalid_request_error")
    result = run(generate_with(cls, handler))
    assert result.error.request_id is None
    assert marker not in result.error.model_dump_json()
    assert marker not in project_logs(caplog)


@pytest.mark.parametrize(("value", "expected"), [
    ("req_5ToKen7QA", "req_5ToKen7QA"),
    ("req_token", None),
    ("token-req1", None),
    ("req_api-key_1", None),
    ("req_apikey", None),
    ("req_akiafaketestonly0000", "req_akiafaketestonly0000"),  # AWS distingue mayúsculas
    ("0f8fad5b-d9cb-469f-a165-70867728950e", "0f8fad5b-d9cb-469f-a165-70867728950e"),
])
def test_r03_sanitize_uses_segment_boundaries(value, expected):
    assert _sanitize_request_id(value) == expected
