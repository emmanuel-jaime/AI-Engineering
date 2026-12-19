import pytest
from pydantic import ValidationError

from clients import AnthropicClient, OpenAIClient
from manager import AsyncLLMManager, ConfigurationError
from schemas import ChatMessage, ModelConfig, validate_messages

ENV_VARS = [
    "LLM_PROVIDER", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_MODEL", "ANTHROPIC_MODEL",
    "LLM_TEMPERATURE", "LLM_MAX_TOKENS", "LLM_MAX_RETRIES", "LLM_TIMEOUT",
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)


# --- schemas ----------------------------------------------------------------

@pytest.mark.parametrize("temperature", [-0.1, 2.1])
def test_temperature_must_be_between_0_and_2(temperature):
    with pytest.raises(ValidationError):
        ModelConfig(model="m", temperature=temperature)


@pytest.mark.parametrize("max_tokens", [0, -5])
def test_max_tokens_must_be_positive(max_tokens):
    with pytest.raises(ValidationError):
        ModelConfig(model="m", max_tokens=max_tokens)


def test_chat_message_rejects_unknown_role_and_empty_content():
    with pytest.raises(ValidationError):
        ChatMessage(role="robot", content="hola")
    with pytest.raises(ValidationError):
        ChatMessage(role="user", content="   ")


def test_validate_messages_accepts_dicts():
    msgs = validate_messages([{"role": "user", "content": "hola"}])
    assert msgs == [ChatMessage(role="user", content="hola")]


# --- manager ----------------------------------------------------------------

@pytest.mark.parametrize(("provider", "cls"), [("openai", OpenAIClient), ("Anthropic", AnthropicClient)])
def test_manager_picks_client_from_env(monkeypatch, provider, cls):
    monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setenv(cls.api_key_env, "test-key")
    client = AsyncLLMManager().get_client()
    assert isinstance(client, cls)
    assert client.config.model == cls.default_model


def test_manager_reads_optional_settings(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "otro-modelo")
    monkeypatch.setenv("LLM_TEMPERATURE", "0.2")
    monkeypatch.setenv("LLM_MAX_TOKENS", "256")
    config = AsyncLLMManager().get_client().config
    assert config == ModelConfig(model="otro-modelo", temperature=0.2, max_tokens=256)


def test_manager_requires_provider():
    with pytest.raises(ConfigurationError, match="LLM_PROVIDER"):
        AsyncLLMManager()


def test_manager_rejects_unknown_provider(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    with pytest.raises(ConfigurationError, match="no es válido"):
        AsyncLLMManager()


def test_manager_requires_api_key(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    with pytest.raises(ConfigurationError, match="ANTHROPIC_API_KEY"):
        AsyncLLMManager().get_client()


def test_manager_rejects_invalid_temperature(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("LLM_TEMPERATURE", "3")
    with pytest.raises(ConfigurationError, match="temperature"):
        AsyncLLMManager().get_client()
