"""StockLens entry point: build a pipeline from settings and run it once.

``python main.py`` (or ``python main.py discover``) runs the growth stock discovery pipeline;
``python main.py research`` runs the research pipeline. Schedule repeated runs outside the
application.
"""

from __future__ import annotations

import argparse
import logging
import sys
from typing import Any

from ai.clients.anthropic import AnthropicClient
from ai.clients.deepseek import DeepSeekClient
from ai.clients.ollama import OllamaClient
from config import Settings
from db.discovery_repository import PostgresDiscoveryRepository
from db.research_repository import PostgresResearchRepository
from discovery.interfaces import DiscoveryRepository, FinancialDataProvider
from discovery.pipeline import DiscoveryPipeline
from discovery.steps.base import DiscoveryStep
from discovery.steps.collect import CollectFundamentalsStep
from discovery.steps.discover import DiscoverCompaniesStep
from discovery.steps.filter_universe import FilterUniverseStep
from discovery.steps.metrics import CalculateGrowthMetricsStep
from discovery.steps.normalize import NormalizeFinancialsStep
from discovery.steps.notify import NotifyDiscoveryStep
from discovery.steps.persist import PersistResultsStep
from discovery.steps.rank import RankCandidatesStep
from discovery.steps.score import ScoreCandidatesStep
from discovery.steps.screen import ScreenCandidatesStep
from log_setup import configure_logging
from models import RunStatus
from notifiers.telegram import TelegramNotifier
from renderers.html import HtmlReportRenderer
from research.analyst import LLMAnalyst
from research.interfaces import DataCollector, LLMClient, ResearchRepository
from research.pipeline import ResearchPipeline
from research.steps.analyze import AnalyzeCompaniesStep
from research.steps.base import ResearchStep
from research.steps.collect import CollectDataStep
from research.steps.notify import NotifyStep
from research.steps.report import RenderReportStep
from research.steps.synthesize import SynthesizePortfolioStep
from sources.discovery.fmp import FmpClient
from sources.discovery.sec_edgar import SecEdgarClient
from sources.research.rss import RssNewsCollector
from sources.research.sec import SecFilingsCollector
from sources.research.yahoo import YahooFinanceCollector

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


def build_research_pipeline(settings: Settings, repository: ResearchRepository) -> ResearchPipeline:
    """The research pipeline. Settings only this command needs are checked here, before any
    adapter is built; settings both commands need are checked by ``Settings`` validators."""
    if not settings.ticker_list:
        raise ValueError("TICKERS must contain at least one ticker")
    analyst = LLMAnalyst(
        build_llm_client(settings), investment_horizon=settings.investment_horizon_years
    )
    logger.info("Analysis provider configured", extra={"provider": settings.analysis_provider})
    steps: list[ResearchStep] = [
        CollectDataStep(
            build_collectors(settings),
            repository,
            stale_data_hours=settings.stale_data_hours,
            market_data_stale_hours=settings.market_data_stale_hours,
        ),
        AnalyzeCompaniesStep(analyst, repository),
        SynthesizePortfolioStep(analyst, investment_horizon=settings.investment_horizon_years),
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
    return ResearchPipeline(steps, repository)


def build_discovery_pipeline(
    settings: Settings, repository: DiscoveryRepository
) -> DiscoveryPipeline:
    """The growth stock discovery pipeline. Settings only this command needs are checked here,
    before any adapter is built; settings both commands need are checked by ``Settings``
    validators."""
    if settings.fmp_api_key is None:
        raise ValueError("FMP_API_KEY is required for python main.py discover")
    if not settings.discovery_themes:
        raise ValueError("discovery.universe.themes must define at least one theme")
    fmp = FmpClient(
        api_key=settings.fmp_api_key.get_secret_value(),
        base_url=settings.fmp_base_url,
        timeout_seconds=settings.request_timeout_seconds,
    )
    verifier: FinancialDataProvider | None = None
    if settings.discovery_verification_provider == "sec":
        if "example.com" in settings.sec_user_agent:
            raise ValueError(
                "Set SEC_USER_AGENT (or data.sources.sec.user_agent) to a real contact address; "
                "SEC rejects requests without one"
            )
        verifier = SecEdgarClient(
            settings.sec_user_agent, timeout_seconds=settings.request_timeout_seconds
        )
    themes = settings.discovery_themes
    exchanges = [exchange.upper() for exchange in settings.discovery_exchanges]
    steps: list[DiscoveryStep] = [
        DiscoverCompaniesStep(
            fmp,
            themes,
            exchanges=exchanges,
            min_market_cap=settings.discovery_min_market_cap_usd,
            max_companies_per_theme=settings.discovery_max_companies_per_theme,
        ),
        FilterUniverseStep(
            fmp,
            fmp,
            themes,
            exchanges=exchanges,
            min_market_cap=settings.discovery_min_market_cap_usd,
            min_avg_dollar_volume=settings.discovery_min_avg_dollar_volume_usd,
            batch_size=settings.discovery_batch_size,
        ),
        CollectFundamentalsStep(
            fmp,
            verifier,
            annual_periods=settings.discovery_annual_periods,
            quarterly_periods=settings.discovery_quarterly_periods,
        ),
        NormalizeFinancialsStep(
            acquisition_revenue_ratio=settings.discovery_acquisition_revenue_ratio,
            verification_tolerance=settings.discovery_verification_tolerance,
        ),
        CalculateGrowthMetricsStep(),
        ScreenCandidatesStep(
            min_history_years=settings.discovery_min_history_years,
            max_filing_age_days=settings.discovery_max_filing_age_days,
            revenue_yoy_min=settings.discovery_revenue_yoy_min,
            revenue_cagr_min=settings.discovery_revenue_cagr_min,
            max_dilution=settings.discovery_max_dilution,
            max_net_debt_to_ebitda=settings.discovery_max_net_debt_to_ebitda,
        ),
        ScoreCandidatesStep(
            weights=settings.discovery_weights,
            percentile_weight=settings.discovery_percentile_weight,
            min_peer_group_size=settings.discovery_min_peer_group_size,
            min_coverage=settings.discovery_min_coverage,
        ),
        RankCandidatesStep(),
        PersistResultsStep(repository),
    ]
    if settings.telegram_bot_token and settings.telegram_chat_id:
        steps.append(
            NotifyDiscoveryStep(
                TelegramNotifier(
                    bot_token=settings.telegram_bot_token.get_secret_value(),
                    chat_id=settings.telegram_chat_id,
                    timeout_seconds=settings.request_timeout_seconds,
                ),
                top_n=settings.discovery_notify_top_n,
            )
        )
    return DiscoveryPipeline(steps, repository, run_config=_discovery_run_config(settings))


def _discovery_run_config(settings: Settings) -> dict[str, Any]:
    """Every setting that shapes a discovery result, stored with the run and fingerprinted so
    scores from different configurations are never mistaken for comparable ones. The notify
    setting only shapes the message, not a result, so it is left out."""
    fields = [
        name
        for name in Settings.model_fields
        if name.startswith("discovery_")
        and name not in ("discovery_themes", "discovery_notify_top_n")
    ]
    config: dict[str, Any] = {name: str(getattr(settings, name)) for name in sorted(fields)}
    config["discovery_themes"] = [
        theme.model_dump(mode="json") for theme in settings.discovery_themes
    ]
    return config


def run_research(settings: Settings) -> int:
    repository = PostgresResearchRepository(settings.database_url)
    try:
        ctx = build_research_pipeline(settings, repository).run(settings.ticker_list)
    finally:
        repository.close()
    return 1 if ctx.run.status == RunStatus.FAILED else 0


def run_discovery(settings: Settings) -> int:
    repository = PostgresDiscoveryRepository(settings.database_url)
    try:
        ctx = build_discovery_pipeline(settings, repository).run()
    finally:
        repository.close()
    return 1 if ctx.run.status == RunStatus.FAILED else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python main.py", description="StockLens: one run.")
    parser.add_argument(
        "command",
        nargs="?",
        choices=("research", "discover"),
        default="discover",
        help="discover (default): growth stock screen; research: cited company research",
    )
    args = parser.parse_args(argv)
    settings = Settings()
    configure_logging(settings.log_level)
    if args.command == "research":
        return run_research(settings)
    return run_discovery(settings)


if __name__ == "__main__":
    sys.exit(main())
