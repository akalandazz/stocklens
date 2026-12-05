from __future__ import annotations

from decimal import Decimal

from discovery.screening import growth_preferences, screen_fundamentals
from discovery.steps.base import DiscoveryContext, DiscoveryStep
from discovery.steps.common import record_candidate_failure, reject_candidate


class ScreenCandidatesStep(DiscoveryStep):
    """Apply the hard fundamental filters (history, positive revenue, recent filings) and
    record the soft growth preferences, which never reject.

    Reads ``financials`` and ``metrics``; writes ``preferences`` and REJECTED status with
    reasons. Filing age is measured from the run's start date, so a rerun on the same data
    and day gives the same result.
    """

    name = "screen_candidates"

    def __init__(
        self,
        *,
        min_history_years: int,
        max_filing_age_days: int,
        revenue_yoy_min: Decimal,
        revenue_cagr_min: Decimal,
        max_dilution: Decimal,
        max_net_debt_to_ebitda: Decimal,
    ) -> None:
        if min_history_years < 1 or max_filing_age_days < 1:
            raise ValueError("min_history_years and max_filing_age_days must be at least 1")
        self._min_history_years = min_history_years
        self._max_filing_age_days = max_filing_age_days
        self._revenue_yoy_min = revenue_yoy_min
        self._revenue_cagr_min = revenue_cagr_min
        self._max_dilution = max_dilution
        self._max_net_debt_to_ebitda = max_net_debt_to_ebitda

    def run(self, ctx: DiscoveryContext) -> None:
        as_of = ctx.run.started_at.date()
        for candidate in ctx.active_candidates():
            try:
                if candidate.financials is None or candidate.metrics is None:
                    raise RuntimeError("Metrics were not calculated")
                reasons = screen_fundamentals(
                    candidate.financials,
                    as_of=as_of,
                    min_history_years=self._min_history_years,
                    max_filing_age_days=self._max_filing_age_days,
                )
                candidate.preferences = growth_preferences(
                    candidate.metrics,
                    revenue_yoy_min=self._revenue_yoy_min,
                    revenue_cagr_min=self._revenue_cagr_min,
                    max_dilution=self._max_dilution,
                    max_net_debt_to_ebitda=self._max_net_debt_to_ebitda,
                )
            except Exception as exc:
                record_candidate_failure(ctx, candidate, self.name, exc)
                continue
            if reasons:
                reject_candidate(candidate, self.name, reasons)
            else:
                candidate.stage = self.name
