"""Deterministic, versioned scoring. Pure functions, no I/O; no LLM is involved.

Growth score (100 points, weights configurable, default):
    revenue_growth 20, acceleration 10, earnings 15, profitability 15, fcf 15,
    financial_health 15, dilution 5, consistency 5.
Each component first gets an absolute 0..1 value from fixed thresholds (``absolute_components``).
When the company's peer group (its first theme) has at least ``min_peer_group_size`` scored
peers with data for the component, that value is blended with the company's percentile among
them: ``(1 - w) * absolute + w * percentile``. Missing components earn no points. A company is
scored only if the weights of the components it has data for reach ``min_coverage`` and it has
revenue-growth and financial-health data; otherwise it is recorded as unscored with the reason.

Quality score (100 points, absolute only): profitability 40, fcf 30, financial_health 30.
Valuation is not scored yet. Ranks order scored companies for screening; they are not
recommendations.

Change SCORING_VERSION whenever thresholds or formulas here change, so stored scores from
different algorithms are never compared as equals.
"""

from __future__ import annotations

import hashlib
import json
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any

from discovery.models import CandidateScore, GrowthMetrics, ScoreComponent, ScoreType

SCORING_VERSION = "growth-v1"
GROWTH_COMPONENTS = (
    "revenue_growth",
    "acceleration",
    "earnings",
    "profitability",
    "fcf",
    "financial_health",
    "dilution",
    "consistency",
)
REQUIRED_COMPONENTS = ("revenue_growth", "financial_health")
QUALITY_WEIGHTS = {"profitability": 40, "fcf": 30, "financial_health": 30}

ONE = Decimal(1)
ZERO = Decimal(0)
_POINTS = Decimal("0.01")
_RATIO = Decimal("0.0001")


def validate_weights(weights: dict[str, int]) -> dict[str, int]:
    if set(weights) != set(GROWTH_COMPONENTS):
        raise ValueError(f"Scoring weights must name exactly: {', '.join(GROWTH_COMPONENTS)}")
    if any(weight < 0 for weight in weights.values()):
        raise ValueError("Scoring weights must not be negative")
    if sum(weights.values()) != 100:
        raise ValueError(f"Scoring weights must sum to 100, not {sum(weights.values())}")
    return {name: weights[name] for name in GROWTH_COMPONENTS}


def ramp(value: Decimal | None, low: Decimal | str, high: Decimal | str) -> Decimal | None:
    """0 at ``low``, 1 at ``high``, linear in between and clamped. ``low`` may exceed ``high``
    for measures where smaller is better."""
    if value is None:
        return None
    start, end = Decimal(low), Decimal(high)
    fraction = (value - start) / (end - start)
    return min(ONE, max(ZERO, fraction))


def absolute_components(metrics: GrowthMetrics) -> dict[str, Decimal | None]:
    """Each component's 0..1 value from fixed thresholds, or None without data."""
    flags = set(metrics.flags)
    operating = (
        ONE
        if "operating_income_turned_positive" in flags
        else ramp(metrics.operating_income_growth, "0", "0.5")
    )
    eps = ONE if "eps_diluted_turned_positive" in flags else ramp(metrics.eps_growth, "0", "0.5")
    return {
        "revenue_growth": _mean(
            ramp(metrics.revenue_yoy, "0", "0.4"),
            ramp(metrics.revenue_cagr_3y, "0", "0.4"),
            ramp(metrics.revenue_ttm_yoy, "0", "0.4"),
        ),
        "acceleration": ramp(metrics.revenue_acceleration, "-0.1", "0.1"),
        "earnings": _mean(operating, eps, ramp(metrics.operating_margin_change, "-0.05", "0.05")),
        "profitability": _mean(
            ramp(metrics.gross_margin, "0.2", "0.7"),
            ramp(metrics.operating_margin, "-0.2", "0.25"),
            ramp(metrics.gross_margin_change, "-0.05", "0.05"),
        ),
        # Negative free cash flow is not disqualifying: an improving margin still earns points.
        "fcf": _mean(
            ramp(metrics.fcf_margin, "-0.2", "0.25"),
            ramp(metrics.fcf_margin_change, "-0.1", "0.1"),
        ),
        "financial_health": _mean(_leverage(metrics, flags), _equity_cover(metrics, flags)),
        "dilution": ramp(metrics.share_dilution, "0.1", "0"),
        "consistency": metrics.growth_consistency,
    }


def percentile(value: Decimal, peers: list[Decimal]) -> Decimal:
    """Midrank of ``value`` among ``peers`` (which include it), from 0 (lowest) to 1."""
    if len(peers) < 2:
        return Decimal("0.5")
    below = sum(1 for peer in peers if peer < value)
    ties = sum(1 for peer in peers if peer == value) - 1
    return (Decimal(below) + Decimal(ties) / 2) / Decimal(len(peers) - 1)


def score_growth(
    absolutes: dict[str, dict[str, Decimal | None]],
    peer_groups: dict[str, str | None],
    *,
    weights: dict[str, int],
    percentile_weight: Decimal,
    min_peer_group_size: int,
    min_coverage: Decimal,
) -> dict[str, CandidateScore]:
    """Growth scores for every symbol in ``absolutes``. Only scored companies form the peer
    groups, so a company without enough data never moves another company's percentile."""
    total_weight = Decimal(sum(weights.values()))
    coverage = {
        symbol: Decimal(sum(w for name, w in weights.items() if values[name] is not None))
        / total_weight
        for symbol, values in absolutes.items()
    }
    missing_required = {
        symbol: [name for name in REQUIRED_COMPONENTS if values[name] is None]
        for symbol, values in absolutes.items()
    }
    eligible = sorted(
        symbol
        for symbol in absolutes
        if coverage[symbol] >= min_coverage and not missing_required[symbol]
    )

    scores: dict[str, CandidateScore] = {}
    for symbol in sorted(absolutes):
        values = absolutes[symbol]
        if symbol not in eligible:
            scores[symbol] = CandidateScore(
                score_type=ScoreType.GROWTH,
                scoring_version=SCORING_VERSION,
                scored=False,
                coverage=_q(coverage[symbol], _RATIO),
                components=[
                    _component(name, weight, ZERO, values[name], None)
                    for name, weight in weights.items()
                ],
                reason=_unscored_reason(coverage[symbol], min_coverage, missing_required[symbol]),
            )
            continue
        group = peer_groups.get(symbol)
        components = []
        for name, weight in weights.items():
            value = values[name]
            if value is None:
                components.append(_component(name, weight, ZERO, None, None))
                continue
            peers = [
                peer_value
                for peer in eligible
                if peer_groups.get(peer) == group
                and (peer_value := absolutes[peer][name]) is not None
            ]
            rank = None
            blended = value
            if len(peers) >= min_peer_group_size:
                rank = percentile(value, peers)
                blended = (ONE - percentile_weight) * value + percentile_weight * rank
            components.append(_component(name, weight, blended, value, rank))
        scores[symbol] = CandidateScore(
            score_type=ScoreType.GROWTH,
            scoring_version=SCORING_VERSION,
            scored=True,
            total=sum((c.points for c in components), ZERO),
            coverage=_q(coverage[symbol], _RATIO),
            components=components,
        )
    return scores


def score_quality(values: dict[str, Decimal | None]) -> CandidateScore:
    """Quality from absolute thresholds only; every quality component needs data."""
    components = []
    for name, weight in QUALITY_WEIGHTS.items():
        value = values[name]
        components.append(_component(name, weight, value or ZERO, value, None))
    missing = [name for name in QUALITY_WEIGHTS if values[name] is None]
    covered = sum(w for name, w in QUALITY_WEIGHTS.items() if values[name] is not None)
    coverage = _q(Decimal(covered) / Decimal(sum(QUALITY_WEIGHTS.values())), _RATIO)
    if missing:
        return CandidateScore(
            score_type=ScoreType.QUALITY,
            scoring_version=SCORING_VERSION,
            scored=False,
            coverage=coverage,
            components=components,
            reason="missing " + ", ".join(missing),
        )
    return CandidateScore(
        score_type=ScoreType.QUALITY,
        scoring_version=SCORING_VERSION,
        scored=True,
        total=sum((c.points for c in components), ZERO),
        coverage=coverage,
        components=components,
    )


def screening_ranks(scores: dict[str, CandidateScore]) -> dict[str, int]:
    """1 for the highest growth score; ties go to higher coverage, then to the symbol."""
    scored = [
        (symbol, score.total, score.coverage)
        for symbol, score in scores.items()
        if score.scored and score.total is not None
    ]
    ordered = sorted(scored, key=lambda item: (-item[1], -item[2], item[0]))
    return {symbol: rank for rank, (symbol, _, _) in enumerate(ordered, start=1)}


def config_fingerprint(config: dict[str, Any]) -> str:
    """Identifies the exact thresholds and weights behind a run's scores."""
    payload = json.dumps(
        {"scoring_version": SCORING_VERSION, **config}, sort_keys=True, default=str
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _leverage(metrics: GrowthMetrics, flags: set[str]) -> Decimal | None:
    if metrics.net_debt is not None and metrics.net_debt <= 0:
        return ONE  # net cash
    if metrics.net_debt_to_ebitda is not None:
        return ramp(metrics.net_debt_to_ebitda, "4", "0")
    if metrics.net_debt is not None and "non_positive_ebitda" in flags:
        return ZERO  # net debt with no earnings to service it
    return None


def _equity_cover(metrics: GrowthMetrics, flags: set[str]) -> Decimal | None:
    if "non_positive_equity" in flags:
        return ZERO
    return ramp(metrics.debt_to_equity, "2", "0")


def _component(
    name: str,
    weight: int,
    fraction: Decimal,
    absolute: Decimal | None,
    rank: Decimal | None,
) -> ScoreComponent:
    return ScoreComponent(
        name=name,
        max_points=Decimal(weight),
        points=_q(Decimal(weight) * fraction, _POINTS),
        has_data=absolute is not None,
        absolute=None if absolute is None else _q(absolute, _RATIO),
        percentile=None if rank is None else _q(rank, _RATIO),
    )


def _unscored_reason(coverage: Decimal, minimum: Decimal, missing: list[str]) -> str:
    parts = []
    if coverage < minimum:
        parts.append(f"weighted data coverage {coverage:.0%} below {minimum:.0%}")
    if missing:
        parts.append("missing required " + ", ".join(missing))
    return "; ".join(parts)


def _mean(*values: Decimal | None) -> Decimal | None:
    present = [value for value in values if value is not None]
    if not present:
        return None
    return sum(present, ZERO) / Decimal(len(present))


def _q(value: Decimal, places: Decimal) -> Decimal:
    return value.quantize(places, rounding=ROUND_HALF_EVEN)
