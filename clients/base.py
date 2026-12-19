"""Interfaz común para todos los proveedores de LLM."""

import json
import logging
import math
import re
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
from types import ModuleType
from typing import Any, ClassVar, Self

import httpx2

from schemas import (
    ChatMessage,
    ClientOptions,
    ErrorType,
    LLMError,
    LLMResponse,
    MessagesInput,
    ModelConfig,
    StreamError,
    validate_messages,
)

logger = logging.getLogger(__name__)

# Espera máxima que aceptamos de un encabezado Retry-After. Si el proveedor pide
# más, no se reintenta: se devuelve el error con `retry_after` para que el
# llamador decida. (El SDK de OpenAI corta en 120 s; el de Anthropic no tiene tope.)
MAX_RETRY_AFTER_SECONDS = 60.0

# Errores 429 que no se resuelven esperando: requieren acción sobre la facturación.
PERMANENT_QUOTA_CODES = frozenset({
    "insufficient_quota",
    "credit_balance_exhausted",
    "organization_spend_limit_exceeded",
    "project_spend_limit_exceeded",
    "api_key_spend_limit_exceeded",
    "organization_usage_limit_exceeded",
    "billing_error",
})

# Tipos de error que los proveedores envían dentro de un stream SSE (HTTP 200).
SERVER_ERROR_TYPES = frozenset({
    "overloaded_error", "api_error", "server_error", "service_unavailable_error",
    "server_is_overloaded",
})

_SAFE_ID = re.compile(r"^[A-Za-z0-9_\-]{1,128}$")


class BaseLLMClient(ABC):
    """Clase base abstracta: cada proveedor implementa generate() y stream().

    Los reintentos con backoff exponencial y jitter (429, 408, 409, 5xx, errores
    de conexión y timeouts) los hace el SDK oficial según `max_retries`; este
    cliente solo los frena cuando reintentar no sirve (cuota agotada o un
    Retry-After demasiado largo). Si la llamada termina fallando, el cliente NO
    propaga la excepción: generate() devuelve un LLMResponse con `error` y
    stream() emite un último fragmento de tipo StreamError.
    """

    # Cada subclase completa estos atributos.
    provider: ClassVar[str]
    api_key_env: ClassVar[str]
    model_env: ClassVar[str]
    default_model: ClassVar[str]
    sdk: ClassVar[ModuleType]  # módulo `openai` o `anthropic` (jerarquías de errores paralelas)

    def __init__(self, config: ModelConfig, max_retries: int = 2, timeout: float = 60.0) -> None:
        self.config = config
        # Lanza pydantic.ValidationError si max_retries o timeout no son válidos.
        self.options = ClientOptions(max_retries=max_retries, timeout=timeout)

    @property
    def max_retries(self) -> int:
        return self.options.max_retries

    # --- interfaz pública --------------------------------------------------

    @abstractmethod
    async def generate(
        self, messages: MessagesInput, config: ModelConfig | None = None
    ) -> LLMResponse:
        """Devuelve la respuesta completa del modelo."""

    @abstractmethod
    def stream(
        self, messages: MessagesInput, config: ModelConfig | None = None
    ) -> AsyncIterator[str]:
        """Generador asíncrono: emite los fragmentos de texto a medida que llegan.

        Las subclases lo implementan como `async def` con `yield`. Si la
        operación falla o la respuesta llega incompleta, el último fragmento es
        un StreamError.
        """

    @abstractmethod
    async def close(self) -> None:
        """Cierra las conexiones HTTP del SDK."""

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.close()

    # --- utilidades compartidas -------------------------------------------

    def _prepare(
        self, messages: MessagesInput, config: ModelConfig | None
    ) -> tuple[list[ChatMessage], ModelConfig]:
        return validate_messages(messages), config or self.config

    def _sdk_options(self, sdk_options: dict[str, Any]) -> dict[str, Any]:
        """Opciones para el constructor del SDK, con el control de reintentos instalado."""
        http_client = sdk_options.pop("http_client", None) or self.sdk.DefaultAsyncHttpxClient()
        install_retry_guard(http_client)
        return {
            "max_retries": self.options.max_retries,
            "timeout": self.options.timeout,
            "http_client": http_client,
            **sdk_options,
        }

    def _to_llm_error(self, exc: Exception) -> LLMError:
        """Traduce una excepción del SDK a un LLMError controlado y sin datos del proveedor."""
        sdk = self.sdk
        http_status = getattr(exc, "status_code", None)
        # Un error dentro de un stream llega con HTTP 200: no es un estado de error HTTP.
        status = http_status if isinstance(http_status, int) and http_status >= 400 else None
        err_type, err_code = _provider_error_fields(exc)
        labels = {err_type, err_code} - {None}
        response = getattr(exc, "response", None)
        retry_after = _parse_retry_after(response.headers) if response is not None else None
        retries = _retries_taken(exc)
        tries = f" (tras {retries} reintento{'s' if retries != 1 else ''})" if retries else ""

        # El orden importa: primero las categorías más específicas.
        if isinstance(exc, sdk.APITimeoutError):
            kind, msg, retryable = ErrorType.TIMEOUT, f"La API no respondió a tiempo{tries}.", True
        elif isinstance(exc, sdk.APIConnectionError):
            kind, msg, retryable = (
                ErrorType.NETWORK,
                f"No se pudo conectar con la API{tries}. Revisá tu conexión a internet.",
                True,
            )
        elif labels & PERMANENT_QUOTA_CODES or status == 402:
            kind, msg, retryable = (
                ErrorType.QUOTA,
                "Cuota o saldo agotado: revisá la facturación de la cuenta. Reintentar no lo resuelve.",
                False,
            )
        elif status == 429 or "rate_limit_error" in labels:
            wait = f" El proveedor pide esperar {retry_after:.0f} s." if retry_after else ""
            kind, msg, retryable = (
                ErrorType.RATE_LIMIT,
                f"Límite de tasa alcanzado{tries}.{wait or ' Esperá unos segundos y volvé a intentar.'}",
                True,
            )
        elif status in (401, 403):
            kind, msg, retryable = (
                ErrorType.AUTHENTICATION,
                f"API key inválida o sin permisos. Revisá {self.api_key_env} en el .env.",
                False,
            )
        elif status == 408:
            kind, msg, retryable = ErrorType.TIMEOUT, f"La API cortó la solicitud por tiempo{tries}.", True
        elif status == 409:
            kind, msg, retryable = ErrorType.CONFLICT, f"Conflicto transitorio en la API{tries}.", True
        elif (status is not None and status >= 500) or labels & SERVER_ERROR_TYPES:
            kind, msg, retryable = (
                ErrorType.SERVER,
                f"Error o sobrecarga del proveedor{tries}. Probá de nuevo más tarde.",
                True,
            )
        elif status == 404:
            kind, msg, retryable = (
                ErrorType.BAD_REQUEST,
                f"Modelo o recurso no encontrado. Revisá {self.model_env} en el .env.",
                False,
            )
        elif status is not None and 400 <= status < 500:
            kind, msg, retryable = (
                ErrorType.BAD_REQUEST,
                "La API rechazó la solicitud: revisá el modelo y los parámetros.",
                False,
            )
        else:
            kind, msg, retryable = (
                ErrorType.UNKNOWN,
                f"Error inesperado del SDK ({type(exc).__name__}).",
                False,
            )

        error = LLMError(
            type=kind,
            message=msg,
            provider=self.provider,
            status_code=status,
            retryable=retryable,
            retries=retries,
            retry_after=retry_after,
            request_id=_safe_request_id(exc),
        )
        self._log(error)
        return error

    def _log(self, error: LLMError) -> None:
        # Solo campos controlados: nunca el mensaje ni el cuerpo que envió el proveedor.
        logger.warning(
            "llm_error provider=%s type=%s status=%s retries=%s request_id=%s",
            error.provider, error.type, error.status_code, error.retries, error.request_id,
        )

    def _error_response(self, exc: Exception, config: ModelConfig) -> LLMResponse:
        return LLMResponse(provider=self.provider, model=config.model, error=self._to_llm_error(exc))

    def _logical_error(self, kind: ErrorType, retryable: bool = False) -> LLMError:
        """Errores detectados en una respuesta HTTP exitosa (negativa, stream incompleto, etc.)."""
        messages = {
            ErrorType.REFUSAL: "El modelo se negó a responder esta solicitud o la filtró.",
            ErrorType.INCOMPLETE: "El stream terminó sin la señal de finalización: la respuesta está incompleta.",
            ErrorType.INVALID_RESPONSE: "La API devolvió una respuesta sin contenido utilizable.",
        }
        error = LLMError(type=kind, message=messages[kind], provider=self.provider, retryable=retryable)
        self._log(error)
        return error

    @staticmethod
    def _stream_error(error: LLMError, emitted: bool) -> StreamError:
        # Si ya se emitió texto, el error va en una línea aparte.
        return StreamError(error, prefix="\n" if emitted else "")


# --- control de reintentos del SDK -----------------------------------------

def install_retry_guard(http_client: httpx2.AsyncClient) -> httpx2.AsyncClient:
    """Agrega un hook de respuesta que marca `x-should-retry: false` cuando reintentar no sirve.

    Ambos SDK obedecen ese encabezado antes de reintentar, así que se conserva
    una única política de reintentos (la del SDK) sin duplicarla.
    """
    hooks = http_client.event_hooks
    if _retry_guard not in hooks.get("response", []):
        http_client.event_hooks = {**hooks, "response": [*hooks.get("response", []), _retry_guard]}
    return http_client


async def _retry_guard(response: httpx2.Response) -> None:
    if response.status_code < 400:
        return
    retry_after = _parse_retry_after(response.headers)
    stop = retry_after is not None and retry_after > MAX_RETRY_AFTER_SECONDS
    if not stop and response.status_code == 429:
        await response.aread()
        try:
            body = response.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            body = None
        stop = bool(_fields_from_body(body) & PERMANENT_QUOTA_CODES)
    if stop:
        response.headers["x-should-retry"] = "false"


# --- helpers ----------------------------------------------------------------

def _fields_from_body(body: object) -> set[str]:
    if not isinstance(body, dict):
        return set()
    inner = body.get("error") if isinstance(body.get("error"), dict) else body
    return {v for v in (inner.get("type"), inner.get("code")) if isinstance(v, str)}


def _provider_error_fields(exc: Exception) -> tuple[str | None, str | None]:
    """(type, code) del error del proveedor, venga como atributo o en el cuerpo."""
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        inner = body.get("error") if isinstance(body.get("error"), dict) else body
        err_type, err_code = inner.get("type"), inner.get("code")
    else:
        err_type, err_code = None, None
    err_type = err_type or getattr(exc, "type", None)
    err_code = err_code or getattr(exc, "code", None)
    return (
        err_type if isinstance(err_type, str) else None,
        err_code if isinstance(err_code, str) else None,
    )


def _retries_taken(exc: Exception) -> int:
    """Reintentos realmente hechos: el SDK los anota en el encabezado de cada solicitud."""
    request = getattr(exc, "request", None)
    try:
        return int(request.headers.get("x-stainless-retry-count", 0)) if request is not None else 0
    except (ValueError, RuntimeError):
        return 0


def _parse_retry_after(headers: httpx2.Headers) -> float | None:
    """Segundos que pide esperar el proveedor (retry-after-ms, retry-after o fecha HTTP)."""
    seconds = _raw_retry_after(headers)
    return seconds if seconds is not None and math.isfinite(seconds) and seconds > 0 else None


def _raw_retry_after(headers: httpx2.Headers) -> float | None:
    if (ms := headers.get("retry-after-ms")) is not None:
        try:
            return float(ms) / 1000
        except ValueError:
            pass
    value = headers.get("retry-after")
    if value is None:
        return None
    try:
        return float(value)
    except ValueError:
        try:
            return (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()
        except (TypeError, ValueError):
            return None


def _safe_request_id(exc: Exception) -> str | None:
    request_id = getattr(exc, "request_id", None)
    return request_id if isinstance(request_id, str) and _SAFE_ID.match(request_id) else None
