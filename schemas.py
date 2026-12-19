"""Modelos de Pydantic: entrada (mensajes), configuración del modelo y respuesta unificada."""

from collections.abc import Sequence
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

type Role = Literal["system", "user", "assistant"]


class ChatMessage(BaseModel):
    """Un mensaje de la conversación, común a todos los proveedores."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    role: Role
    content: str = Field(min_length=1)


# Los métodos de los clientes aceptan ChatMessage o diccionarios equivalentes;
# todo se valida y se convierte a ChatMessage antes de llegar al SDK.
type MessagesInput = Sequence[ChatMessage | dict[str, str]]

_messages_adapter = TypeAdapter(list[ChatMessage])


def validate_messages(messages: MessagesInput) -> list[ChatMessage]:
    """Valida la lista de mensajes. Lanza pydantic.ValidationError si algo no cumple el esquema."""
    validated = _messages_adapter.validate_python(list(messages))
    if not validated:
        raise ValueError("La lista de mensajes no puede estar vacía.")
    return validated


class ModelConfig(BaseModel):
    """Parámetros de generación del modelo."""

    # frozen: una asignación posterior no puede saltarse la validación.
    model_config = ConfigDict(extra="forbid", frozen=True)

    model: str = Field(min_length=1, description="Identificador del modelo del proveedor.")
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_tokens: int = Field(default=4096, gt=0)


class ClientOptions(BaseModel):
    """Opciones de robustez del cliente HTTP, validadas igual que ModelConfig."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_retries: int = Field(default=2, ge=0, le=10)
    timeout: float = Field(default=60.0, gt=0, le=600, allow_inf_nan=False)


class ErrorType(StrEnum):
    RATE_LIMIT = "rate_limit"
    QUOTA = "quota"
    NETWORK = "network"
    TIMEOUT = "timeout"
    AUTHENTICATION = "authentication"
    BAD_REQUEST = "bad_request"
    CONFLICT = "conflict"
    SERVER = "server"
    REFUSAL = "refusal"
    INCOMPLETE = "incomplete"
    INVALID_RESPONSE = "invalid_response"
    UNKNOWN = "unknown"


class LLMError(BaseModel):
    """Error controlado: lo que devuelve el cliente en lugar de propagar la excepción.

    Solo contiene datos controlados por este proyecto: nunca el texto libre que
    devuelve el proveedor, que podría incluir información sensible.
    """

    type: ErrorType
    message: str
    provider: str
    status_code: int | None = None
    retryable: bool = False
    retries: int = 0
    retry_after: float | None = None
    request_id: str | None = None

    def as_text(self) -> str:
        code = f" HTTP {self.status_code}" if self.status_code else ""
        return f"[ERROR {self.provider}/{self.type}{code}] {self.message}"


class StreamError(str):
    """Último fragmento de stream() cuando la operación falla.

    Es un `str` para que un consumidor que solo imprime texto siga funcionando,
    pero se distingue del texto del modelo con `isinstance(chunk, StreamError)`
    y expone el error estructurado en `.error`.
    """

    error: LLMError

    def __new__(cls, error: LLMError, prefix: str = "") -> "StreamError":
        chunk = super().__new__(cls, prefix + error.as_text())
        chunk.error = error
        return chunk


class TokenUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0


class LLMResponse(BaseModel):
    """Respuesta completa de generate(), con el mismo formato para cualquier proveedor."""

    provider: str
    model: str
    content: str = ""
    finish_reason: str | None = None
    usage: TokenUsage | None = None
    error: LLMError | None = None

    @property
    def ok(self) -> bool:
        return self.error is None
