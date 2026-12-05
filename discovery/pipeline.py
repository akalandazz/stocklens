"""Runs the discovery steps once and records the outcome of the run."""

from __future__ import annotations

import logging
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from core.pipeline import decide_status, run_steps, validate_steps
from discovery.interfaces import DiscoveryRepository
from discovery.models import CandidateStatus, DiscoveryRun
from discovery.scoring import SCORING_VERSION, config_fingerprint
from discovery.steps.base import DiscoveryContext, DiscoveryStep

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
        self._steps = validate_steps(steps, DiscoveryStep)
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
        failed_step = run_steps(self._steps, ctx, pipeline="discovery")
        self._finish(ctx, failed_step)
        return ctx

    def _finish(self, ctx: DiscoveryContext, failed_step: str | None) -> None:
        candidates = [ctx.candidates[symbol] for symbol in sorted(ctx.candidates)]
        failed = [c for c in candidates if c.status == CandidateStatus.FAILED]
        # Rejected candidates are a normal screening outcome: an empty universe fails the run.
        ctx.run.status = decide_status(
            failed_step=failed_step,
            succeeded=bool(candidates),
            failed=bool(failed),
            issues=ctx.issues,
        )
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
