from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from ai.clients.anthropic import AnthropicClient
from ai.clients.deepseek import DeepSeekClient
from ai.clients.ollama import OllamaClient
from config import CONFIG_PATH_ENV, SECRET_FIELDS, YAML_PATHS, Settings, _leaves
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
        "TICKERS",
        "RSS_FEEDS",
        "LOG_LEVEL",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
        "FMP_API_KEY",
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


def _write_config(monkeypatch, tmp_path: Path, text: str) -> None:
    path = tmp_path / "config.yml"
    path.write_text(text, encoding="utf-8")
    monkeypatch.setenv(CONFIG_PATH_ENV, str(path))


def test_settings_are_read_from_the_nested_yaml_file(monkeypatch, tmp_path) -> None:
    _write_config(
        monkeypatch,
        tmp_path,
        "ai:\n"
        "  providers:\n"
        "    ollama:\n"
        "      model: llama3\n"
        "research:\n"
        "  universe:\n"
        "    tickers: [nvda, tsla, nvda]\n"
        "data:\n"
        "  sources:\n"
        "    rss:\n"
        "      feeds:\n"
        "        - https://example.com/feed\n"
        "app:\n"
        "  logging:\n"
        "    level: debug\n",
    )
    settings = _settings()
    assert settings.ollama_model == "llama3"
    assert settings.ticker_list == ["NVDA", "TSLA"]
    assert settings.rss_feed_urls == ["https://example.com/feed"]
    assert settings.log_level == "DEBUG"


def test_environment_overrides_the_yaml_file(monkeypatch, tmp_path) -> None:
    _write_config(
        monkeypatch,
        tmp_path,
        "ai:\n  provider: anthropic\nresearch:\n  universe:\n    tickers: [NVDA]\n",
    )
    monkeypatch.setenv("ANALYSIS_PROVIDER", "ollama")
    monkeypatch.setenv("TICKERS", "abb, rok")
    settings = _settings()
    assert settings.analysis_provider == "ollama"
    assert settings.ticker_list == ["ABB", "ROK"]


def test_missing_yaml_file_falls_back_to_defaults() -> None:
    settings = _settings()
    assert settings.ticker_list == ["SYM", "ISRG", "ROK"]
    assert settings.rss_feed_urls == []


@pytest.mark.parametrize(
    ("text", "name"),
    [
        (
            "ai:\n  providers:\n    deepseek:\n      api_key: value\n",
            "ai.providers.deepseek.api_key",
        ),
        ("database_url: value\n", "database_url"),
        ("notify:\n  telegram:\n    chat_id: value\n", "notify.telegram.chat_id"),
    ],
)
def test_secrets_in_the_yaml_file_are_rejected(monkeypatch, tmp_path, text, name) -> None:
    _write_config(monkeypatch, tmp_path, text)
    with pytest.raises(ValueError, match=rf"must not contain secrets \({name}\)"):
        _settings()


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("ai:\n  providers:\n    ollama:\n      modle: llama3\n", "ai.providers.ollama.modle"),
        ("ollama_model: llama3\n", "ollama_model"),  # the old flat layout
        ("ai: deepseek\n", "ai"),
    ],
)
def test_unknown_keys_in_the_yaml_file_are_rejected(monkeypatch, tmp_path, text, name) -> None:
    _write_config(monkeypatch, tmp_path, text)
    with pytest.raises(ValueError, match=rf"unknown settings: {name}$"):
        _settings()


def test_every_non_secret_setting_has_a_yaml_path() -> None:
    assert sorted(YAML_PATHS.values()) == sorted(set(Settings.model_fields) - SECRET_FIELDS)


def test_repository_config_file_sets_every_yaml_path(monkeypatch) -> None:
    path = Path(__file__).parents[2] / "config.yml"
    monkeypatch.setenv(CONFIG_PATH_ENV, str(path))
    settings = _settings(deepseek_api_key="key", anthropic_api_key="key")
    assert settings.ticker_list
    leaf_paths = {keys for keys, _ in _leaves(yaml.safe_load(path.read_text(encoding="utf-8")))}
    assert leaf_paths == set(YAML_PATHS)


def test_discovery_weights_must_sum_to_100() -> None:
    with pytest.raises(ValidationError, match="must sum to 100, not 101"):
        _settings(discovery_weight_dilution=6)


def test_discovery_settings_are_read_from_the_yaml_file(monkeypatch, tmp_path) -> None:
    _write_config(
        monkeypatch,
        tmp_path,
        "discovery:\n"
        "  universe:\n"
        "    themes:\n"
        "      - name: robotics\n"
        "        industries: [Industrial - Machinery]\n"
        "        include_symbols: [rok]\n"
        "  scoring:\n"
        "    min_coverage: 0.75\n",
    )

    settings = _settings()

    assert settings.discovery_min_coverage == Decimal("0.75")
    assert settings.discovery_themes[0].include_symbols == ["ROK"]


def test_a_discovery_theme_without_criteria_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _settings(discovery_themes=[{"name": "empty"}])
