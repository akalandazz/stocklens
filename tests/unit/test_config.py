import pytest
from pydantic import ValidationError

from ai.clients.anthropic import AnthropicClient
from ai.clients.deepseek import DeepSeekClient
from ai.clients.ollama import OllamaClient
from config import Settings
from main import build_llm_client


def _settings(**values) -> Settings:
    return Settings(_env_file=None, **values)


@pytest.fixture(autouse=True)
def _clear_provider_env(monkeypatch) -> None:
    for name in (
        "ANALYSIS_PROVIDER",
        "ANTHROPIC_API_KEY",
        "DEEPSEEK_API_KEY",
        "DEEPSEEK_MODEL",
        "DEEPSEEK_THINKING",
        "OLLAMA_BASE_URL",
        "OLLAMA_MODEL",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
    ):
        monkeypatch.delenv(name, raising=False)


def test_ollama_is_the_default_and_needs_no_anthropic_key() -> None:
    settings = _settings()
    assert settings.analysis_provider == "ollama"
    assert isinstance(build_llm_client(settings), OllamaClient)


def test_anthropic_provider_requires_api_key() -> None:
    with pytest.raises(ValidationError, match="ANTHROPIC_API_KEY is required"):
        _settings(analysis_provider="anthropic", anthropic_api_key="")


def test_anthropic_provider_builds_anthropic_client() -> None:
    settings = _settings(analysis_provider="anthropic", anthropic_api_key="key")
    assert isinstance(build_llm_client(settings), AnthropicClient)


def test_deepseek_provider_requires_api_key() -> None:
    with pytest.raises(ValidationError, match="DEEPSEEK_API_KEY is required"):
        _settings(analysis_provider="deepseek", deepseek_api_key="  ")


def test_deepseek_provider_builds_deepseek_client() -> None:
    settings = _settings(analysis_provider="deepseek", deepseek_api_key="key")
    client = build_llm_client(settings)
    assert isinstance(client, DeepSeekClient)
    assert client.model == "deepseek-flash"


def test_unknown_provider_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _settings(analysis_provider="openai")


def test_telegram_needs_both_token_and_chat_id() -> None:
    with pytest.raises(ValidationError, match="TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID"):
        _settings(telegram_bot_token="token")
