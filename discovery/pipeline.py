"""Runs the discovery steps once and records the outcome. Independent of the research
pipeline: its own context, steps, repository and run table."""

from __future__ import annotations

import logging
import time
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from discovery.interfaces import DiscoveryRepository
from discovery.models import CandidateStatus, DiscoveryRun
from discovery.scoring import SCORING_VERSION, config_fingerprint
from discovery.steps.base import DiscoveryContext, DiscoveryStep
from models import RunStatus

logger = logging.getLogger(__name__)

# How many ranked candidates the run summary lists.
SUMMARY_TOP_N = 25


class DiscoveryPipeline:
    def __init__(
        self,
        steps: list[DiscoveryStep],
        repository: DiscoveryRepository,
        *,
        run_config: dict[str, Any],
    ) -> None:
        for step in steps:
            if not isinstance(step, DiscoveryStep):
                raise TypeError(f"{type(step).__name__} is not a DiscoveryStep")
        self._steps = list(steps)
        self._repository = repository
        self._run_config = dict(run_config)

    def run(self) -> DiscoveryContext:
        ctx = DiscoveryContext(
            run=DiscoveryRun(
                scoring_version=SCORING_VERSION,
                config_fingerprint=config_fingerprint(self._run_config),
                config=self._run_config,
            )
        )
        self._repository.save_run(ctx.run)
        failed_step = None
        for step in self._steps:
            if not self._run_step(step, ctx):
                failed_step = step.name
                break
        self._finish(ctx, failed_step)
        return ctx

    @staticmethod
    def _run_step(step: DiscoveryStep, ctx: DiscoveryContext) -> bool:
        """Run one step; return False when a critical step failed."""
        context = {"step": step.name, "run_id": str(ctx.run.id)}
        logger.info("Discovery step started", extra=context)
        started = time.perf_counter()
        try:
            step.run(ctx)
        except Exception as exc:
            logger.exception("Discovery step failed", extra=context)
            if step.critical:
                ctx.issues.append(f"Step {step.name} failed: {type(exc).__name__}: {exc}")
                return False
            ctx.issues.append(f"Optional step {step.name} failed: {type(exc).__name__}: {exc}")
            return True
        logger.info(
            "Discovery step finished",
            extra={**context, "duration_s": round(time.perf_counter() - started, 1)},
        )
        return True

    def _finish(self, ctx: DiscoveryContext, failed_step: str | None) -> None:
        candidates = [ctx.candidates[symbol] for symbol in sorted(ctx.candidates)]
        failed = [c for c in candidates if c.status == CandidateStatus.FAILED]
        if failed_step is not None or not candidates:
            ctx.run.status = RunStatus.FAILED
        elif failed or ctx.issues:
            ctx.run.status = RunStatus.PARTIAL
        else:
            ctx.run.status = RunStatus.COMPLETED
        ranked = sorted(
            (c for c in candidates if c.screening_rank is not None),
            key=lambda c: c.screening_rank or 0,
        )
        ctx.run.finished_at = datetime.now(UTC)
        ctx.run.summary = {
            "discovered": len(candidates),
            "by_status": dict(sorted(Counter(c.status.value for c in candidates).items())),
            "failed_symbols": {c.symbol: c.error for c in failed},
            "failed_step": failed_step,
            "issues": ctx.issues,
            "top_ranked": [
                {
                    "rank": c.screening_rank,
                    "symbol": c.symbol,
                    "growth_score": str(c.growth_score.total) if c.growth_score else None,
                    "theme": c.peer_group,
                }
                for c in ranked[:SUMMARY_TOP_N]
            ],
        }
        self._repository.save_run(ctx.run)
        logger.info(
            "Discovery run finished",
            extra={
                "run_id": str(ctx.run.id),
                "status": ctx.run.status.value,
                "discovered": len(candidates),
                "ranked": len(ranked),
            },
        )
