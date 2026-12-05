"""Runs the research steps once and records the outcome of the run."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from core.pipeline import decide_status, run_steps, validate_steps
from research.interfaces import ResearchRepository
from research.models import ResearchRun
from research.steps.base import ResearchContext, ResearchStep

logger = logging.getLogger(__name__)


class ResearchPipeline:
    def __init__(self, steps: list[ResearchStep], repository: ResearchRepository) -> None:
        self._steps = validate_steps(steps, ResearchStep)
        self._repository = repository

    def run(self, tickers: list[str]) -> ResearchContext:
        ctx = ResearchContext(run=ResearchRun(), tickers=list(tickers))
        self._repository.save_run(ctx.run)
        failed_step = run_steps(self._steps, ctx, pipeline="research")
        self._finish(ctx, failed_step)
        return ctx

    def _finish(self, ctx: ResearchContext, failed_step: str | None) -> None:
        results = ctx.ordered_results()
        completed = [result.ticker for result in results if result.completed]
        failed = [ticker for ticker in ctx.tickers if ticker not in completed]
        ctx.run.status = decide_status(
            failed_step=failed_step,
            succeeded=bool(completed),
            failed=bool(failed),
            issues=ctx.issues,
        )
        ctx.run.finished_at = datetime.now(UTC)
        ctx.run.summary = {
            "requested": len(ctx.tickers),
            "completed": len(completed),
            "failed_tickers": failed,
            "company_errors": {r.ticker: r.error for r in results if r.error is not None},
            "failed_step": failed_step,
            "issues": ctx.issues,
            "report_path": ctx.report_path,
        }
        self._repository.save_run(ctx.run)
        logger.info(
            "Research run finished",
            extra={
                "run_id": str(ctx.run.id),
                "status": ctx.run.status.value,
                "report_path": ctx.report_path,
            },
        )
