from functools import cached_property
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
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
    tickers: str = "SYM,ISRG,ROK"
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None
    sec_user_agent: str = "StockLens Research contact@example.com"
    rss_feeds: str = ""
    news_max_age_days: int = Field(default=30, ge=1)
    request_timeout_seconds: float = Field(default=30, gt=0, le=300)
    # Model calls generate thousands of tokens and take far longer than data requests.
    anthropic_timeout_seconds: float = Field(default=600, gt=0, le=1800)
    stale_data_hours: int = Field(default=4320, ge=1)
    market_data_stale_hours: int = Field(default=72, ge=1)
    investment_horizon_years: str = "1-3"
    report_dir: str = "reports"
    log_level: str = "INFO"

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
        tickers = list(
            dict.fromkeys(t.strip().upper() for t in self.tickers.split(",") if t.strip())
        )
        if not tickers:
            raise ValueError("TICKERS must contain at least one ticker")
        return tickers

    @cached_property
    def rss_feed_urls(self) -> list[str]:
        return [feed.strip() for feed in self.rss_feeds.split(",") if feed.strip()]
