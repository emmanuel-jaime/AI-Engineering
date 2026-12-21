"""Interfaz común para todos los proveedores de LLM."""

import json
import logging
import math
import re
import time
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from email.utils import mktime_tz, parsedate_tz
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
# llamador decida. (El SDK de OpenAI respeta esperas de hasta 120 s; el de
# Anthropic, de hasta unos 49 días.)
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
        # El request ID pasa por el mismo filtro que en el error estructurado.
        logger.warning(
            "llm_error provider=%s type=%s status=%s retries=%s request_id=%s",
            error.provider, error.type, error.status_code, error.retries,
            _sanitize_request_id(error.request_id),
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
    # Se toma la mayor interpretación de las cabeceras: si alguna supera el tope, no se
    # reintenta. `inf > 60` es True: una espera infinita o desbordada también corta.
    hint = _retry_after_hint(response.headers)
    stop = hint is not None and hint > MAX_RETRY_AFTER_SECONDS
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
    """La mayor espera finita y positiva que pide el proveedor (para informar), o None.

    Se elige aparte del máximo que usa el guard: una señal infinita corta los
    reintentos, pero no debe ocultar una espera finita que sí se puede informar.
    """
    finite = [s for s in _retry_after_candidates(headers) if math.isfinite(s) and s > 0]
    return max(finite) if finite else None


def _retry_after_hint(headers: httpx2.Headers) -> float | None:
    """La mayor espera que algún SDK podría tomar de las cabeceras, en segundos; `inf` si es infinita."""
    hints = _retry_after_candidates(headers)
    return max(hints) if hints else None


def _retry_after_candidates(headers: httpx2.Headers) -> list[float]:
    """Todas las esperas, en segundos, que un SDK podría leer de las cabeceras.

    Los SDK no coinciden en qué cabecera manda cuando hay más de una: Anthropic
    usa `retry-after-ms` si se puede convertir a número; OpenAI la descarta si
    tiene un formato atípico (`1_000`, dígitos Unicode, `-1e-400`) o un valor
    infinito, y pasa a `retry-after`. Como ninguna precedencia única coincide con
    los dos, se devuelven todas las interpretaciones y el guard corta si
    cualquiera supera el tope: toda espera que aplique un SDK sale de una de
    ellas. Se omiten NaN y valores que no son números ni fechas; sin ninguna
    indicación válida, el SDK conserva su backoff.
    """
    hints: list[float] = []
    for name, divisor in (("retry-after-ms", 1000), ("retry-after", 1)):
        value = headers.get(name)
        if value is None:
            continue
        try:
            seconds = float(value) / divisor  # float() desborda a inf con valores como 1e309
        except ValueError:
            # Como en los SDK, `retry-after` se interpreta como fecha solo si no es un número.
            if name == "retry-after":
                hints.extend(_seconds_until_http_date(value))
            continue
        if not math.isnan(seconds):
            hints.append(seconds)
    return hints


def _seconds_until_http_date(value: str) -> list[float]:
    """Segundos hasta una fecha HTTP (IMF-fixdate, RFC 850 o asctime; sin zona = UTC).

    El año de dos dígitos de RFC 850 admite dos lecturas: la de la biblioteca
    estándar (69-99 → 19xx, que usa Anthropic) y la ventana móvil de 50 años de
    RFC 9110, sección 5.6.7 (que usa OpenAI). Se devuelven las dos.
    """
    try:
        parsed = parsedate_tz(value)
    except (TypeError, ValueError, OverflowError):
        return []
    if parsed is None:
        return []
    years = {parsed[0]}
    if value.strip(" \t").find(",") > 3:  # día de la semana completo: formato RFC 850
        now = time.gmtime(time.time())
        limit = now.tm_year + 50
        year = limit // 100 * 100 + parsed[0] % 100
        if (year, *parsed[1:6]) > (limit, *now[1:6]):
            year -= 100
        years.add(year)
    seconds = []
    for year in years:
        try:
            seconds.append(float(mktime_tz((year, *parsed[1:])) - time.time()))
        except (TypeError, ValueError, OverflowError, OSError):
            continue
    return seconds


# Formas típicas de credenciales: prefijos de clave (OpenAI/Anthropic sk-, GitHub,
# Slack, GitLab, etc.) y palabras como `token` o `secret`. Se buscan como segmentos
# completos (al inicio o después de `-`/`_`), no como subcadenas: así se detecta una
# clave pegada a otro texto (`req_sk-...`) sin descartar IDs opacos válidos en los
# que esas letras aparecen por azar (`req_5ToKen7QA`).
_SEGMENT_START = r"(?:^|(?<=[-_]))"
_SEGMENT_END = r"(?=$|[-_])"
_CREDENTIAL_LIKE = re.compile(
    rf"{_SEGMENT_START}(?:sk|rk|pk|sess|ghp|gho|ghu|ghs|ghr|github_pat|glpat|xox[abposr])[-_]"
    rf"|{_SEGMENT_START}(?:api[-_]?key|secret|token|pass(?:word|wd)?|bearer){_SEGMENT_END}",
    re.IGNORECASE,
)
# Claves de AWS y Google: distinguen mayúsculas y tienen longitud fija.
_CLOUD_KEY = re.compile(rf"{_SEGMENT_START}(?:(?:AKIA|ASIA)[A-Z0-9]{{16}}{_SEGMENT_END}|AIza[0-9A-Za-z_-]{{35}})")


def _sanitize_request_id(value: object) -> str | None:
    """Request ID apto para el error y el log: formato de ID y sin forma de credencial."""
    if (
        not isinstance(value, str)
        or not _SAFE_ID.match(value)
        or _CREDENTIAL_LIKE.search(value)
        or _CLOUD_KEY.search(value)
    ):
        return None
    return value


def _safe_request_id(exc: Exception) -> str | None:
    return _sanitize_request_id(getattr(exc, "request_id", None))
