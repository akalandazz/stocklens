from __future__ import annotations

from research.interfaces import CompanyAnalyst, ResearchRepository
from research.models import CompanyResult, CompanyStatus
from research.steps.base import ResearchContext, ResearchStep
from research.steps.common import record_company_failure
from research.steps.validation import validate_analysis


class AnalyzeCompaniesStep(ResearchStep):
    """Analyse every collected bundle, validate its citations, and save the analysis.

    Reads ``ctx.bundles``; writes a completed or failed ``ctx.results`` entry per bundle.
    """

    name = "analyze"

    def __init__(self, analyst: CompanyAnalyst, repository: ResearchRepository) -> None:
        self._analyst = analyst
        self._repository = repository

    def run(self, ctx: ResearchContext) -> None:
        for ticker in ctx.tickers:
            bundle = ctx.bundles.get(ticker)
            if bundle is None:
                continue  # collection failed and already recorded the result
            try:
                analysis = validate_analysis(self._analyst.analyze(bundle), bundle)
                analysis.limitations.extend(bundle.collection_issues)
                self._repository.save_analysis(ctx.run.id, ticker, analysis)
            except Exception as exc:
                record_company_failure(ctx, self._repository, ticker, exc, bundle.snapshot)
                continue
            ctx.results[ticker] = CompanyResult(
                ticker=ticker,
                snapshot=bundle.snapshot,
                analysis=analysis,
                status=CompanyStatus.COMPLETED,
            )
