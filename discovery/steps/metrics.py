from __future__ import annotations

from discovery.metrics import calculate_growth_metrics
from discovery.steps.base import DiscoveryContext, DiscoveryStep
from discovery.steps.common import record_candidate_failure


class CalculateGrowthMetricsStep(DiscoveryStep):
    """Compute the deterministic growth metrics (see ``discovery/metrics.py``).

    Reads ``financials``; writes ``metrics``.
    """

    name = "calculate_growth_metrics"

    def run(self, ctx: DiscoveryContext) -> None:
        for candidate in ctx.active_candidates():
            try:
                if candidate.financials is None:
                    raise RuntimeError("Financials were not normalized")
                candidate.metrics = calculate_growth_metrics(candidate.financials)
            except Exception as exc:
                record_candidate_failure(ctx, candidate, self.name, exc)
                continue
            candidate.stage = self.name
