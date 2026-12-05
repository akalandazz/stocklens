from __future__ import annotations

from decimal import Decimal

from discovery.interfaces import CompanyUniverseProvider, MarketDataProvider
from discovery.models import Candidate, CandidateStatus, RejectionReason, Theme
from discovery.screening import match_themes, screen_universe
from discovery.steps.base import DiscoveryContext, DiscoveryStep
from discovery.steps.common import record_candidate_failure, reject_candidate


class FilterUniverseStep(DiscoveryStep):
    """Apply the cheap hard filters before any statements are fetched: exchange, market cap,
    average daily dollar volume and the theme keyword test.

    Reads the active ``ctx.candidates``; writes their ``profile``, ``market`` and ``themes`` and
    sets ELIGIBLE or REJECTED. Eligible companies beyond ``batch_size`` are SKIPPED (the largest
    by market cap are kept), which bounds the provider requests one run makes.
    """

    name = "filter_universe"

    def __init__(
        self,
        universe: CompanyUniverseProvider,
        market: MarketDataProvider,
        themes: list[Theme],
        *,
        exchanges: list[str],
        min_market_cap: Decimal,
        min_avg_dollar_volume: Decimal,
        batch_size: int,
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be at least 1")
        self._universe = universe
        self._market = market
        self._themes = list(themes)
        self._exchanges = list(exchanges)
        self._min_market_cap = min_market_cap
        self._min_avg_dollar_volume = min_avg_dollar_volume
        self._batch_size = batch_size

    def run(self, ctx: DiscoveryContext) -> None:
        for candidate in ctx.active_candidates():
            try:
                candidate.profile = self._universe.get_profile(candidate.symbol)
                candidate.market = self._market.get_market_data(candidate.symbol)
            except Exception as exc:
                record_candidate_failure(ctx, candidate, self.name, exc)
                continue
            candidate.themes = match_themes(
                self._themes, candidate.themes, candidate.symbol, candidate.profile.description
            )
            reasons = screen_universe(
                candidate.profile,
                candidate.market,
                candidate.themes,
                exchanges=self._exchanges,
                min_market_cap=self._min_market_cap,
                min_avg_dollar_volume=self._min_avg_dollar_volume,
            )
            if reasons:
                reject_candidate(candidate, self.name, reasons)
                continue
            candidate.status = CandidateStatus.ELIGIBLE
            candidate.stage = self.name

        eligible = sorted(ctx.active_candidates(), key=_largest_first)
        for candidate in eligible[self._batch_size :]:
            candidate.status = CandidateStatus.SKIPPED
            candidate.stage = self.name
            candidate.rejection_reasons.append(
                RejectionReason(
                    code="batch_limit",
                    detail=f"Only the {self._batch_size} largest eligible companies are "
                    "analysed per run",
                )
            )


def _largest_first(candidate: Candidate) -> tuple[Decimal, str]:
    market_cap = candidate.market.market_cap if candidate.market else None
    return -(market_cap or Decimal(0)), candidate.symbol
