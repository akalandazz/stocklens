"""Runs a fixed list of steps once and records the outcome of the run."""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime

from models import RunStatus
from research.interfaces import ResearchRepository
from research.models import PipelineRun
from research.steps.base import RunContext, Step

logger = logging.getLogger(__name__)


class Pipeline:
    def __init__(self, steps: list[Step], repository: ResearchRepository) -> None:
        for step in steps:
            if not isinstance(step, Step):
                raise TypeError(f"{type(step).__name__} is not a Step")
        self._steps = list(steps)
        self._repository = repository

    def run(self, tickers: list[str]) -> RunContext:
        ctx = RunContext(run=PipelineRun(), tickers=list(tickers))
        self._repository.save_run(ctx.run)
        failed_step = None
        for step in self._steps:
            if not self._run_step(step, ctx):
                failed_step = step.name
                break
        self._finish(ctx, failed_step)
        return ctx

    @staticmethod
    def _run_step(step: Step, ctx: RunContext) -> bool:
        """Run one step; return False when a critical step failed."""
        context = {"step": step.name, "run_id": str(ctx.run.id)}
        logger.info("Step started", extra=context)
        started = time.perf_counter()
        try:
            step.run(ctx)
        except Exception as exc:
            logger.exception("Step failed", extra=context)
            if step.critical:
                ctx.issues.append(f"Step {step.name} failed: {type(exc).__name__}: {exc}")
                return False
            ctx.issues.append(f"Optional step {step.name} failed: {type(exc).__name__}: {exc}")
            return True
        logger.info(
            "Step finished",
            extra={**context, "duration_s": round(time.perf_counter() - started, 1)},
        )
        return True

    def _finish(self, ctx: RunContext, failed_step: str | None) -> None:
        results = ctx.ordered_results()
        completed = [result.ticker for result in results if result.completed]
        failed = [ticker for ticker in ctx.tickers if ticker not in completed]
        if failed_step is not None or not completed:
            ctx.run.status = RunStatus.FAILED
        elif failed or ctx.issues:
            ctx.run.status = RunStatus.PARTIAL
        else:
            ctx.run.status = RunStatus.COMPLETED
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
