import os
from functools import cached_property
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    NoDecode,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)

# Non-secret settings live in this YAML file; STOCKLENS_CONFIG points to another one.
CONFIG_PATH_ENV = "STOCKLENS_CONFIG"
DEFAULT_CONFIG_PATH = "config.yml"
# These come only from the environment or .env, never from the committed YAML file.
SECRET_FIELDS = frozenset(
    {
        "database_url",
        "anthropic_api_key",
        "deepseek_api_key",
        "telegram_bot_token",
        "telegram_chat_id",
    }
)


def _comma_list(value: Any) -> Any:
    if value is None:
        return []
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return value


# Where each non-secret setting lives in config.yml. The field names (and so the env var
# names, e.g. ANALYSIS_PROVIDER) stay flat; only the YAML file is nested.
YAML_PATHS: dict[tuple[str, ...], str] = {
    ("ai", "provider"): "analysis_provider",
    ("ai", "providers", "ollama", "base_url"): "ollama_base_url",
    ("ai", "providers", "ollama", "model"): "ollama_model",
    ("ai", "providers", "ollama", "num_ctx"): "ollama_num_ctx",
    ("ai", "providers", "ollama", "think"): "ollama_think",
    ("ai", "providers", "ollama", "timeout_seconds"): "ollama_timeout_seconds",
    ("ai", "providers", "anthropic", "model"): "anthropic_model",
    ("ai", "providers", "anthropic", "timeout_seconds"): "anthropic_timeout_seconds",
    ("ai", "providers", "deepseek", "base_url"): "deepseek_base_url",
    ("ai", "providers", "deepseek", "model"): "deepseek_model",
    ("ai", "providers", "deepseek", "thinking"): "deepseek_thinking",
    ("ai", "providers", "deepseek", "timeout_seconds"): "deepseek_timeout_seconds",
    ("research", "universe", "tickers"): "tickers",
    ("research", "investment", "horizon_years"): "investment_horizon_years",
    ("data", "sources", "sec", "user_agent"): "sec_user_agent",
    ("data", "sources", "rss", "feeds"): "rss_feeds",
    ("data", "collection", "news_max_age_days"): "news_max_age_days",
    ("data", "collection", "request_timeout_seconds"): "request_timeout_seconds",
    ("data", "freshness", "stale_data_hours"): "stale_data_hours",
    ("data", "freshness", "market_data_stale_hours"): "market_data_stale_hours",
    ("app", "output", "report_dir"): "report_dir",
    ("app", "logging", "level"): "log_level",
}
# A YAML key with one of these names is a secret, wherever it is nested.
_SECRET_KEY_NAMES = SECRET_FIELDS | {"api_key", "bot_token", "token", "chat_id", "password"}


def _leaves(data: Any, path: tuple[str, ...] = ()) -> list[tuple[tuple[str, ...], Any]]:
    """Every value in a nested mapping with its key path; lists and scalars are leaves."""
    if isinstance(data, dict) and (data or not path):
        return [item for key, value in data.items() for item in _leaves(value, (*path, key))]
    return [(path, data)]


class _SafeYamlSource(YamlConfigSettingsSource):
    """Reads the nested config.yml into flat fields, rejecting secrets and unknown keys."""

    def __init__(self, settings_cls: type[BaseSettings]) -> None:
        path = Path(os.environ.get(CONFIG_PATH_ENV) or DEFAULT_CONFIG_PATH)
        super().__init__(settings_cls, yaml_file=path, yaml_file_encoding="utf-8")

    def _read_files(self, files: Any, deep_merge: bool = False) -> dict[str, Any]:
        path = self.yaml_file_path
        leaves = _leaves(super()._read_files(files, deep_merge=deep_merge))
        secrets = [".".join(keys) for keys, _ in leaves if keys[-1] in _SECRET_KEY_NAMES]
        if secrets:
            raise ValueError(
                f"{path} must not contain secrets ({', '.join(secrets)}); put them in .env"
            )
        unknown = [".".join(keys) for keys, _ in leaves if keys not in YAML_PATHS]
        if unknown:
            raise ValueError(f"{path} has unknown settings: {', '.join(unknown)}")
        return {YAML_PATHS[keys]: value for keys, value in leaves}


class Settings(BaseSettings):
    """Secrets come from env vars / .env; everything else from config.yml.

    Priority: constructor arguments > env vars > .env > config.yml > defaults.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+psycopg://stocklens:stocklens@localhost:5432/stocklens"
    # Which LLM produces the research analysis.
    analysis_provider: Literal["ollama", "anthropic", "deepseek"] = "ollama"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:latest"
    ollama_num_ctx: int = Field(default=32_768, ge=2048)
    ollama_think: bool = False
    # Local generation is slow.
    ollama_timeout_seconds: float = Field(default=1800, gt=0, le=7200)
    # Required only when ANALYSIS_PROVIDER=anthropic.
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = "claude-opus-5-5"
    # Required only when ANALYSIS_PROVIDER=deepseek.
    deepseek_api_key: SecretStr | None = None
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-flash"
    # Off: the fast non-thinking mode. On: the model reasons before answering (slower).
    deepseek_thinking: bool = False
    deepseek_timeout_seconds: float = Field(default=600, gt=0, le=1800)
    tickers: Annotated[list[str], NoDecode] = ["SYM", "ISRG", "ROK"]
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None
    sec_user_agent: str = "StockLens Research contact@example.com"
    rss_feeds: Annotated[list[str], NoDecode] = []
    news_max_age_days: int = Field(default=30, ge=1)
    request_timeout_seconds: float = Field(default=30, gt=0, le=300)
    # Model calls generate thousands of tokens and take far longer than data requests.
    anthropic_timeout_seconds: float = Field(default=600, gt=0, le=1800)
    stale_data_hours: int = Field(default=4320, ge=1)
    market_data_stale_hours: int = Field(default=72, ge=1)
    investment_horizon_years: str = "1-3"
    report_dir: str = "reports"
    log_level: str = "INFO"

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            _SafeYamlSource(settings_cls),
            file_secret_settings,
        )

    @field_validator("tickers", "rss_feeds", mode="before")
    @classmethod
    def split_comma_list(cls, value):
        # Env vars give "A,B"; YAML gives a list.
        return _comma_list(value)

    @field_validator("anthropic_api_key", "deepseek_api_key", "telegram_bot_token", mode="before")
    @classmethod
    def empty_secret_is_unset(cls, value):
        return value or None

    @model_validator(mode="after")
    def check_credentials(self) -> "Settings":
        keys = {"anthropic": self.anthropic_api_key, "deepseek": self.deepseek_api_key}
        if self.analysis_provider in keys:
            key = keys[self.analysis_provider]
            if key is None or not key.get_secret_value().strip():
                name = self.analysis_provider.upper()
                raise ValueError(
                    f"{name}_API_KEY is required when ANALYSIS_PROVIDER={self.analysis_provider}"
                )
        if bool(self.telegram_bot_token) != bool(self.telegram_chat_id):
            raise ValueError("Configure both TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID, or neither")
        return self

    @field_validator("log_level")
    @classmethod
    def normalize_log_level(cls, value: str) -> str:
        normalized = value.upper()
        if normalized not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR, or CRITICAL")
        return normalized

    @cached_property
    def ticker_list(self) -> list[str]:
        tickers = list(dict.fromkeys(t.strip().upper() for t in self.tickers if t.strip()))
        if not tickers:
            raise ValueError("TICKERS must contain at least one ticker")
        return tickers

    @cached_property
    def rss_feed_urls(self) -> list[str]:
        return [feed.strip() for feed in self.rss_feeds if feed.strip()]
