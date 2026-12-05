from __future__ import annotations

from decimal import Decimal

from discovery.normalize import normalize_financials
from discovery.steps.base import DiscoveryContext, DiscoveryStep
from discovery.steps.common import record_candidate_failure


class NormalizeFinancialsStep(DiscoveryStep):
    """Align periods, adjust for splits, flag acquisitions and irregular periods, and check the
    primary figures against the verification provider (see ``discovery/normalize.py``).

    Reads ``statements`` and ``verification``; writes ``financials``.
    """

    name = "normalize_financials"

    def __init__(
        self, *, acquisition_revenue_ratio: Decimal, verification_tolerance: Decimal
    ) -> None:
        if acquisition_revenue_ratio <= 0 or verification_tolerance <= 0:
            raise ValueError("acquisition_revenue_ratio and verification_tolerance must be > 0")
        self._acquisition_revenue_ratio = acquisition_revenue_ratio
        self._verification_tolerance = verification_tolerance

    def run(self, ctx: DiscoveryContext) -> None:
        for candidate in ctx.active_candidates():
            try:
                if candidate.statements is None:
                    raise RuntimeError("No financial statements were collected")
                candidate.financials = normalize_financials(
                    candidate.statements,
                    candidate.verification,
                    acquisition_revenue_ratio=self._acquisition_revenue_ratio,
                    verification_tolerance=self._verification_tolerance,
                )
            except Exception as exc:
                record_candidate_failure(ctx, candidate, self.name, exc)
                continue
            candidate.stage = self.name
