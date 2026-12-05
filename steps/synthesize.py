from __future__ import annotations

import logging

from interfaces import PortfolioSynthesizer
from models import PortfolioReport
from steps.base import RunContext, Step
from steps.validation import validate_portfolio_citations

logger = logging.getLogger(__name__)


class SynthesizePortfolioStep(Step):
    """Build the portfolio report from the company results.

    Reads ``ctx.results``; writes ``ctx.report``. If synthesis fails, the report is still
    produced without a comparative assessment, and the failure is added to ``ctx.issues``.
    """

    name = "synthesize"

    def __init__(self, synthesizer: PortfolioSynthesizer, investment_horizon: str) -> None:
        self._synthesizer = synthesizer
        self._horizon = investment_horizon

    def run(self, ctx: RunContext) -> None:
        results = ctx.ordered_results()
        caveats = [
            f"Analysis unavailable for {result.ticker}; exclude it from comparative conclusions."
            for result in results
            if result.status != "completed"
        ]
        if not any(result.status == "completed" for result in results):
            caveats.append("No company analysis completed; no investment comparison is available.")
            ctx.report = self._empty_report(ctx, caveats)
            return
        try:
            report = self._synthesizer.synthesize(ctx.run.id, results, self._horizon)
            validate_portfolio_citations(report.comparative_assessment, results)
        except Exception as exc:
            logger.exception("Portfolio synthesis failed", extra={"run_id": str(ctx.run.id)})
            message = f"Portfolio synthesis unavailable: {type(exc).__name__}: {exc}"
            ctx.issues.append(message)
            ctx.report = self._empty_report(ctx, caveats + [message])
            return
        report.caveats = list(dict.fromkeys(report.caveats + caveats))
        ctx.report = report

    def _empty_report(self, ctx: RunContext, caveats: list[str]) -> PortfolioReport:
        return PortfolioReport(
            run_id=ctx.run.id,
            investment_horizon=self._horizon,
            companies=ctx.ordered_results(),
            caveats=caveats,
        )
