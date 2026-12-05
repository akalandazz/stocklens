from __future__ import annotations

import logging

from discovery.interfaces import DiscoveryRepository
from discovery.steps.base import DiscoveryContext, DiscoveryStep

logger = logging.getLogger(__name__)


class PersistResultsStep(DiscoveryStep):
    """Save every candidate, whatever its status, with its periods, metrics, scores and
    reasons. The pipeline saves the run itself.

    Reads ``ctx.candidates``. A candidate that cannot be saved adds an issue (the run becomes
    PARTIAL) and the next one is saved.
    """

    name = "persist_results"

    def __init__(self, repository: DiscoveryRepository) -> None:
        self._repository = repository

    def run(self, ctx: DiscoveryContext) -> None:
        for symbol in sorted(ctx.candidates):
            try:
                self._repository.save_candidate(ctx.run.id, ctx.candidates[symbol])
            except Exception as exc:
                logger.exception(
                    "Could not persist discovery candidate",
                    extra={"symbol": symbol, "run_id": str(ctx.run.id)},
                )
                ctx.issues.append(f"Could not persist {symbol}: {type(exc).__name__}: {exc}")
