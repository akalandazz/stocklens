from __future__ import annotations

import logging

from research.interfaces import ResearchRepository
from research.models import CompanyResult, CompanySnapshot, CompanyStatus
from research.steps.base import ResearchContext

logger = logging.getLogger(__name__)


def record_company_failure(
    ctx: ResearchContext,
    repository: ResearchRepository,
    ticker: str,
    exc: Exception,
    snapshot: CompanySnapshot | None = None,
) -> None:
    """Rule 3: one company's failure becomes a failed result, never an exception."""
    context = {"ticker": ticker, "run_id": str(ctx.run.id)}
    logger.error("Company research failed", extra=context, exc_info=exc)
    error = f"{type(exc).__name__}: {exc}"
    try:
        repository.save_failure(ctx.run.id, ticker, error)
    except Exception:
        logger.exception("Could not persist company failure", extra=context)
    ctx.results[ticker] = CompanyResult(
        ticker=ticker, snapshot=snapshot, error=error, status=CompanyStatus.FAILED
    )
