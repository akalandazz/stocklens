from __future__ import annotations

import logging

from discovery.models import Candidate, CandidateStatus, RejectionReason
from discovery.steps.base import DiscoveryContext

logger = logging.getLogger(__name__)


def record_candidate_failure(
    ctx: DiscoveryContext, candidate: Candidate, step: str, exc: Exception
) -> None:
    """Rule 3: one symbol's failure becomes a failed candidate, never an exception."""
    logger.error(
        "Discovery candidate failed",
        extra={"symbol": candidate.symbol, "step": step, "run_id": str(ctx.run.id)},
        exc_info=exc,
    )
    candidate.status = CandidateStatus.FAILED
    candidate.stage = step
    candidate.error = f"{type(exc).__name__}: {exc}"


def reject_candidate(candidate: Candidate, step: str, reasons: list[RejectionReason]) -> None:
    candidate.status = CandidateStatus.REJECTED
    candidate.stage = step
    candidate.rejection_reasons.extend(reasons)
