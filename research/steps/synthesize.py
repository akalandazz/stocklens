from __future__ import annotations

import logging

from research.interfaces import PortfolioSynthesizer
from research.models import PortfolioAssessment, PortfolioReport
from research.steps.base import ResearchContext, ResearchStep
from research.steps.validation import validate_portfolio_citations

logger = logging.getLogger(__name__)


class SynthesizePortfolioStep(ResearchStep):
    """Build the portfolio report from the company results.

    Reads ``ctx.results``; writes ``ctx.report``. If synthesis fails, the report is still
    produced without a comparative assessment, and the failure is added to ``ctx.issues``.
    """

    name = "synthesize"

    def __init__(self, synthesizer: PortfolioSynthesizer, *, investment_horizon: str) -> None:
        if not investment_horizon.strip():
            raise ValueError("investment_horizon must not be empty")
        self._synthesizer = synthesizer
        self._horizon = investment_horizon

    def run(self, ctx: ResearchContext) -> None:
        results = ctx.ordered_results()
        caveats = [
            f"Analysis unavailable for {result.ticker}; exclude it from comparative conclusions."
            for result in results
            if not result.completed
        ]
        if not any(result.completed for result in results):
            caveats.append("No company analysis completed; no investment comparison is available.")
            ctx.report = self._report(ctx, PortfolioAssessment(), caveats)
            return
        try:
            assessment = self._synthesizer.synthesize(results)
            validate_portfolio_citations(assessment.comparative_assessment, results)
        except Exception as exc:
            logger.exception("Portfolio synthesis failed", extra={"run_id": str(ctx.run.id)})
            message = f"Portfolio synthesis unavailable: {type(exc).__name__}: {exc}"
            ctx.issues.append(message)
            ctx.report = self._report(ctx, PortfolioAssessment(), caveats + [message])
            return
        ctx.report = self._report(ctx, assessment, caveats)

    def _report(
        self, ctx: ResearchContext, assessment: PortfolioAssessment, caveats: list[str]
    ) -> PortfolioReport:
        return PortfolioReport(
            run_id=ctx.run.id,
            investment_horizon=self._horizon,
            companies=ctx.ordered_results(),
            comparative_assessment=assessment.comparative_assessment,
            caveats=list(dict.fromkeys(assessment.caveats + caveats)),
        )
