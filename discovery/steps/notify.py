from __future__ import annotations

from collections import Counter

from discovery.interfaces import DiscoveryNotifier
from discovery.models import Candidate, CandidateStatus, DigestEntry, DiscoveryDigest
from discovery.steps.base import DiscoveryContext, DiscoveryStep


class NotifyDiscoveryStep(DiscoveryStep):
    """Send a digest of the run: counts per status, the top ranked candidates and the failed
    symbols. Optional: a failure here does not fail the run. Runs after ``persist_results`` so
    a delivery failure never keeps candidates from being saved.

    Reads ``ctx.run``, ``ctx.candidates`` and ``ctx.issues``; writes nothing.
    """

    name = "notify"
    critical = False

    def __init__(self, notifier: DiscoveryNotifier, *, top_n: int) -> None:
        if top_n < 1:
            raise ValueError("top_n must be at least 1")
        self._notifier = notifier
        self._top_n = top_n

    def run(self, ctx: DiscoveryContext) -> None:
        candidates = [ctx.candidates[symbol] for symbol in sorted(ctx.candidates)]
        ranked = sorted(
            (c for c in candidates if c.screening_rank is not None),
            key=lambda c: c.screening_rank or 0,
        )
        digest = DiscoveryDigest(
            run_id=ctx.run.id,
            started_at=ctx.run.started_at,
            scoring_version=ctx.run.scoring_version,
            discovered=len(candidates),
            by_status=dict(sorted(Counter(c.status.value for c in candidates).items())),
            top_ranked=[_entry(c) for c in ranked[: self._top_n]],
            ranked_total=len(ranked),
            failed_symbols=[c.symbol for c in candidates if c.status == CandidateStatus.FAILED],
            issue_count=len(ctx.issues),
        )
        self._notifier.send_digest(digest)


def _entry(candidate: Candidate) -> DigestEntry:
    record = candidate.profile or candidate.listing
    score = candidate.growth_score
    return DigestEntry(
        rank=candidate.screening_rank or 0,
        symbol=candidate.symbol,
        name=record.name if record else None,
        theme=candidate.peer_group,
        growth_score=score.total if score else None,
        coverage=score.coverage if score else None,
    )
