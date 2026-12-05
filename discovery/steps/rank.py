from __future__ import annotations

from discovery.models import CandidateScore, CandidateStatus
from discovery.scoring import screening_ranks
from discovery.steps.base import DiscoveryContext, DiscoveryStep


class RankCandidatesStep(DiscoveryStep):
    """Order scored candidates by growth score. The rank is screening output for further
    research, not a recommendation.

    Reads ``growth_score``; writes ``screening_rank``.
    """

    name = "rank_candidates"

    def run(self, ctx: DiscoveryContext) -> None:
        scores: dict[str, CandidateScore] = {
            candidate.symbol: candidate.growth_score
            for candidate in ctx.active_candidates()
            if candidate.status == CandidateStatus.SCORED and candidate.growth_score is not None
        }
        for symbol, rank in screening_ranks(scores).items():
            ctx.candidates[symbol].screening_rank = rank
            ctx.candidates[symbol].stage = self.name
