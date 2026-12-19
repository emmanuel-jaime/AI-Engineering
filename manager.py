"""AsyncLLMManager: elige e instancia el cliente según la variable LLM_PROVIDER."""

import os

from pydantic import ValidationError

from clients import AnthropicClient, BaseLLMClient, OpenAIClient
from schemas import ClientOptions, ModelConfig


class ConfigurationError(Exception):
    """Falta una variable de entorno o tiene un valor inválido."""


class AsyncLLMManager:
    """Lee la configuración de las variables de entorno y devuelve el cliente que corresponde.

    El manager usa `os.getenv`: quien lo use debe cargar antes el `.env`
    (por ejemplo con `dotenv.load_dotenv()`, como hace main.py).

    Variables:
      LLM_PROVIDER        openai | anthropic (obligatoria)
      OPENAI_API_KEY / ANTHROPIC_API_KEY   según el proveedor (obligatoria)
      OPENAI_MODEL / ANTHROPIC_MODEL       opcional, usa el modelo por defecto del cliente
      LLM_TEMPERATURE     opcional, 0 a 2 (default 0.7; Anthropic la ignora)
      LLM_MAX_TOKENS      opcional, > 0 (default 4096)
      LLM_MAX_RETRIES     opcional, 0 a 10 reintentos del SDK ante 429/408/409/5xx/red (default 2)
      LLM_TIMEOUT         opcional, segundos de espera de red por intento, > 0 y <= 600 (default 60)

    Cada llamada a get_client() crea un cliente nuevo con su propio pool de
    conexiones: creá uno por aplicación, reutilizalo y cerralo con `async with`.
    """

    PROVIDERS: dict[str, type[BaseLLMClient]] = {
        OpenAIClient.provider: OpenAIClient,
        AnthropicClient.provider: AnthropicClient,
    }

    def __init__(self, provider: str | None = None) -> None:
        raw = provider or os.getenv("LLM_PROVIDER")
        if not raw:
            raise ConfigurationError(
                f"Definí LLM_PROVIDER en el .env ({' o '.join(self.PROVIDERS)})."
            )
        self.provider = raw.strip().lower()
        if self.provider not in self.PROVIDERS:
            raise ConfigurationError(
                f"LLM_PROVIDER='{raw}' no es válido. Opciones: {', '.join(self.PROVIDERS)}."
            )

    def get_client(self) -> BaseLLMClient:
        client_cls = self.PROVIDERS[self.provider]

        api_key = os.getenv(client_cls.api_key_env)
        if not api_key:
            raise ConfigurationError(f"Falta {client_cls.api_key_env} en el .env.")

        try:
            config = ModelConfig(
                model=os.getenv(client_cls.model_env) or client_cls.default_model,
                **_optional_env(temperature="LLM_TEMPERATURE", max_tokens="LLM_MAX_TOKENS"),
            )
            options = ClientOptions(**_optional_env(max_retries="LLM_MAX_RETRIES", timeout="LLM_TIMEOUT"))
            return client_cls(
                config, api_key, max_retries=options.max_retries, timeout=options.timeout
            )
        except (ValidationError, ValueError) as exc:
            raise ConfigurationError(f"Configuración inválida en el .env:\n{exc}") from exc


def _optional_env(**fields: str) -> dict[str, str]:
    """Devuelve {campo: valor} solo para las variables definidas (Pydantic convierte los tipos)."""
    return {field: value for field, var in fields.items() if (value := os.getenv(var))}
