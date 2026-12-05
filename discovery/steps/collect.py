from __future__ import annotations

import logging

from discovery.interfaces import FinancialDataProvider
from discovery.steps.base import DiscoveryContext, DiscoveryStep
from discovery.steps.common import record_candidate_failure

logger = logging.getLogger(__name__)


class CollectFundamentalsStep(DiscoveryStep):
    """Fetch annual and quarterly statements from the primary provider and, when one is
    configured, annual figures from the verification provider.

    Reads the active ``ctx.candidates``; writes their ``statements`` and ``verification``. A
    failed primary request fails the candidate; a failed verification request only adds a note.
    """

    name = "collect_fundamentals"

    def __init__(
        self,
        financials: FinancialDataProvider,
        verifier: FinancialDataProvider | None,
        *,
        annual_periods: int,
        quarterly_periods: int,
    ) -> None:
        if annual_periods < 3:
            raise ValueError("annual_periods must be at least 3")
        if quarterly_periods < 0:
            raise ValueError("quarterly_periods must not be negative")
        self._financials = financials
        self._verifier = verifier
        self._annual_periods = annual_periods
        self._quarterly_periods = quarterly_periods

    def run(self, ctx: DiscoveryContext) -> None:
        for candidate in ctx.active_candidates():
            try:
                candidate.statements = self._financials.get_financials(
                    candidate.symbol,
                    annual_periods=self._annual_periods,
                    quarterly_periods=self._quarterly_periods,
                )
            except Exception as exc:
                record_candidate_failure(ctx, candidate, self.name, exc)
                continue
            candidate.stage = self.name
            candidate.notes.extend(candidate.statements.issues)
            if self._verifier is None:
                continue
            try:
                candidate.verification = self._verifier.get_financials(
                    candidate.symbol, annual_periods=self._annual_periods, quarterly_periods=0
                )
            except Exception as exc:
                logger.warning(
                    "Verification data unavailable",
                    extra={"symbol": candidate.symbol, "run_id": str(ctx.run.id)},
                    exc_info=exc,
                )
                candidate.notes.append(f"Verification failed: {type(exc).__name__}: {exc}")
                continue
            candidate.notes.extend(candidate.verification.issues)
