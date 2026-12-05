from __future__ import annotations

from decimal import Decimal

from discovery.models import CandidateStatus, RejectionReason
from discovery.scoring import absolute_components, score_growth, score_quality, validate_weights
from discovery.steps.base import DiscoveryContext, DiscoveryStep
from discovery.steps.common import record_candidate_failure


class ScoreCandidatesStep(DiscoveryStep):
    """Give every screened candidate a growth score and a separate quality score
    (see ``discovery/scoring.py``). Scores come only from Python calculations.

    Reads ``metrics`` and ``themes``; writes ``growth_score``, ``quality_score`` and SCORED or
    UNSCORED status (with an ``insufficient_data_coverage`` reason).
    """

    name = "score_candidates"

    def __init__(
        self,
        *,
        weights: dict[str, int],
        percentile_weight: Decimal,
        min_peer_group_size: int,
        min_coverage: Decimal,
    ) -> None:
        if not 0 <= percentile_weight <= 1 or not 0 < min_coverage <= 1:
            raise ValueError("percentile_weight must be in [0, 1] and min_coverage in (0, 1]")
        if min_peer_group_size < 2:
            raise ValueError("min_peer_group_size must be at least 2")
        self._weights = validate_weights(weights)
        self._percentile_weight = percentile_weight
        self._min_peer_group_size = min_peer_group_size
        self._min_coverage = min_coverage

    def run(self, ctx: DiscoveryContext) -> None:
        absolutes = {}
        for candidate in ctx.active_candidates():
            try:
                if candidate.metrics is None:
                    raise RuntimeError("Metrics were not calculated")
                absolutes[candidate.symbol] = absolute_components(candidate.metrics)
            except Exception as exc:
                record_candidate_failure(ctx, candidate, self.name, exc)
        scores = score_growth(
            absolutes,
            {symbol: ctx.candidates[symbol].peer_group for symbol in absolutes},
            weights=self._weights,
            percentile_weight=self._percentile_weight,
            min_peer_group_size=self._min_peer_group_size,
            min_coverage=self._min_coverage,
        )
        for symbol, score in scores.items():
            candidate = ctx.candidates[symbol]
            candidate.growth_score = score
            candidate.quality_score = score_quality(absolutes[symbol])
            candidate.stage = self.name
            if score.scored:
                candidate.status = CandidateStatus.SCORED
            else:
                candidate.status = CandidateStatus.UNSCORED
                candidate.rejection_reasons.append(
                    RejectionReason(code="insufficient_data_coverage", detail=score.reason or "")
                )
