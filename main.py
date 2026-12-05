"""StockLens entry point: build the pipeline from settings and run it once.

Run with ``python main.py``; schedule repeated runs outside the application.
"""

from __future__ import annotations

import logging
import sys

from ai.agents.analyst import LLMAnalyst
from ai.clients.anthropic import AnthropicClient
from ai.clients.base import LLMClient
from ai.clients.deepseek import DeepSeekClient
from ai.clients.ollama import OllamaClient
from collectors.rss import RssNewsCollector
from collectors.sec import SecFilingsCollector
from collectors.yahoo import YahooFinanceCollector
from config import Settings
from db.repository import PostgresRepository
from interfaces import DataCollector, ResearchRepository
from log_setup import configure_logging
from models import RunStatus
from notifiers.telegram import TelegramNotifier
from pipeline import Pipeline
from renderers.html import HtmlReportRenderer
from steps.analyze import AnalyzeCompaniesStep
from steps.base import Step
from steps.collect import CollectDataStep
from steps.notify import NotifyStep
from steps.report import RenderReportStep
from steps.synthesize import SynthesizePortfolioStep

logger = logging.getLogger("stocklens")


def build_llm_client(settings: Settings) -> LLMClient:
    if settings.analysis_provider == "anthropic":
        assert settings.anthropic_api_key is not None  # enforced by Settings validation
        return AnthropicClient(
            api_key=settings.anthropic_api_key.get_secret_value(),
            model=settings.anthropic_model,
            timeout_seconds=settings.anthropic_timeout_seconds,
        )
    if settings.analysis_provider == "deepseek":
        assert settings.deepseek_api_key is not None  # enforced by Settings validation
        return DeepSeekClient(
            api_key=settings.deepseek_api_key.get_secret_value(),
            model=settings.deepseek_model,
            timeout_seconds=settings.deepseek_timeout_seconds,
            base_url=settings.deepseek_base_url,
            thinking=settings.deepseek_thinking,
        )
    return OllamaClient(
        base_url=settings.ollama_base_url,
        model=settings.ollama_model,
        timeout_seconds=settings.ollama_timeout_seconds,
        num_ctx=settings.ollama_num_ctx,
        think=settings.ollama_think,
    )


def build_collectors(settings: Settings) -> list[DataCollector]:
    """The data sources, in merge order. Add or remove a source here only."""
    return [
        YahooFinanceCollector(),
        RssNewsCollector(
            feeds=settings.rss_feed_urls,
            timeout_seconds=settings.request_timeout_seconds,
            news_max_age_days=settings.news_max_age_days,
        ),
        SecFilingsCollector(
            user_agent=settings.sec_user_agent,
            timeout_seconds=settings.request_timeout_seconds,
        ),
    ]


def build_pipeline(settings: Settings, repository: ResearchRepository) -> Pipeline:
    analyst = LLMAnalyst(build_llm_client(settings), settings.investment_horizon_years)
    logger.info("Analysis provider configured", extra={"provider": settings.analysis_provider})
    steps: list[Step] = [
        CollectDataStep(
            build_collectors(settings),
            repository,
            stale_data_hours=settings.stale_data_hours,
            market_data_stale_hours=settings.market_data_stale_hours,
        ),
        AnalyzeCompaniesStep(analyst, repository),
        SynthesizePortfolioStep(analyst, settings.investment_horizon_years),
        RenderReportStep(HtmlReportRenderer(settings.report_dir), repository),
    ]
    if settings.telegram_bot_token and settings.telegram_chat_id:
        steps.append(
            NotifyStep(
                TelegramNotifier(
                    bot_token=settings.telegram_bot_token.get_secret_value(),
                    chat_id=settings.telegram_chat_id,
                    timeout_seconds=settings.request_timeout_seconds,
                )
            )
        )
    return Pipeline(steps, repository)


def main() -> int:
    settings = Settings()
    configure_logging(settings.log_level)
    repository = PostgresRepository(settings.database_url)
    try:
        ctx = build_pipeline(settings, repository).run(settings.ticker_list)
    finally:
        repository.close()
    return 1 if ctx.run.status == RunStatus.FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
