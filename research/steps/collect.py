from __future__ import annotations

import logging
from datetime import UTC, datetime

from research.interfaces import DataCollector, ResearchRepository
from research.models import CompanySnapshot, NewsItem, ResearchBundle, SourceReference
from research.steps.base import ResearchContext, ResearchStep
from research.steps.common import record_company_failure

logger = logging.getLogger(__name__)


class CollectDataStep(ResearchStep):
    """Run every collector for each ticker, merge the results, flag stale data, and save
    the snapshot.

    Writes ``ctx.bundles`` for collected tickers and a failed ``ctx.results`` entry for the rest.
    A collector that raises only adds an issue; a ticker fails when no collector returned a
    snapshot. Data limitations are added to ``bundle.collection_issues`` for the analysis step.
    """

    name = "collect"

    def __init__(
        self,
        collectors: list[DataCollector],
        repository: ResearchRepository,
        *,
        stale_data_hours: int,
        market_data_stale_hours: int,
    ) -> None:
        if not collectors:
            raise ValueError("CollectDataStep needs at least one collector")
        if stale_data_hours < 1 or market_data_stale_hours < 1:
            raise ValueError("stale_data_hours and market_data_stale_hours must be at least 1")
        self._collectors = list(collectors)
        self._repository = repository
        self._stale_data_hours = stale_data_hours
        self._market_data_stale_hours = market_data_stale_hours

    def run(self, ctx: ResearchContext) -> None:
        for ticker in ctx.tickers:
            snapshot = None
            try:
                bundle = self._collect(ticker)
                snapshot = bundle.snapshot
                self._flag_limitations(bundle)
                self._repository.save_snapshot(ctx.run.id, bundle.snapshot)
            except Exception as exc:
                record_company_failure(ctx, self._repository, ticker, exc, snapshot)
                continue
            ctx.bundles[ticker] = bundle

    def _collect(self, ticker: str) -> ResearchBundle:
        """Merge every collector's result. The first snapshot returned wins."""
        snapshot: CompanySnapshot | None = None
        news: list[NewsItem] = []
        filings: list[SourceReference] = []
        issues: list[str] = []
        errors: list[str] = []
        for collector in self._collectors:
            source = type(collector).__name__
            try:
                data = collector.collect(ticker)
            except Exception as exc:
                logger.warning(
                    "Data collector failed",
                    extra={"ticker": ticker, "collector": source},
                    exc_info=exc,
                )
                errors.append(f"{source}: {type(exc).__name__}: {exc}")
                continue
            if snapshot is None:
                snapshot = data.snapshot
            news.extend(data.news)
            filings.extend(data.filings)
            issues.extend(data.issues)
        if snapshot is None:
            detail = "; ".join(errors) or "no collector provides financial data"
            raise RuntimeError(f"No financial snapshot was collected ({detail})")
        issues.extend(f"Data collection failed: {error}" for error in errors)
        return ResearchBundle(
            snapshot=snapshot, news=news, filings=filings, collection_issues=issues
        )

    def _flag_limitations(self, bundle: ResearchBundle) -> None:
        snapshot = bundle.snapshot
        now = datetime.now(UTC)
        if snapshot.as_of is None:
            snapshot.stale = True
        else:
            age_hours = (now - snapshot.as_of).total_seconds() / 3600
            snapshot.stale = age_hours > self._stale_data_hours
        if snapshot.market_data_as_of is not None:
            market_age_hours = (now - snapshot.market_data_as_of).total_seconds() / 3600
            snapshot.market_data_stale = market_age_hours > self._market_data_stale_hours

        issues = bundle.collection_issues
        if snapshot.missing_fields:
            issues.append("Financial fields unavailable: " + ", ".join(snapshot.missing_fields))
        if snapshot.as_of is None:
            issues.append("Financial statement period date unavailable; data treated as stale.")
        elif snapshot.stale:
            issues.append(
                "Latest financial statement exceeds the "
                f"{self._stale_data_hours}-hour freshness threshold."
            )
        if snapshot.market_data_stale:
            issues.append(
                "Latest market quote exceeds the "
                f"{self._market_data_stale_hours}-hour freshness threshold."
            )
        if snapshot.stale:
            logger.warning(
                "Financial data is stale",
                extra={
                    "ticker": snapshot.ticker,
                    "as_of": snapshot.as_of.isoformat() if snapshot.as_of else None,
                },
            )
