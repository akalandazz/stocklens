from decimal import Decimal

import pytest

from discovery.models import CandidateScore, GrowthMetrics, ScoreType
from discovery.scoring import (
    GROWTH_COMPONENTS,
    SCORING_VERSION,
    absolute_components,
    config_fingerprint,
    percentile,
    ramp,
    score_growth,
    score_quality,
    screening_ranks,
    validate_weights,
)

WEIGHTS = {
    "revenue_growth": 20,
    "acceleration": 10,
    "earnings": 15,
    "profitability": 15,
    "fcf": 15,
    "financial_health": 15,
    "dilution": 5,
    "consistency": 5,
}


def _full(value: str) -> dict[str, Decimal | None]:
    return {name: Decimal(value) for name in GROWTH_COMPONENTS}


def _score(absolutes, groups=None, *, min_peer_group_size=5):
    return score_growth(
        absolutes,
        groups or {symbol: "theme" for symbol in absolutes},
        weights=WEIGHTS,
        percentile_weight=Decimal("0.4"),
        min_peer_group_size=min_peer_group_size,
        min_coverage=Decimal("0.7"),
    )


def test_ramp_is_linear_clamped_and_can_run_downhill() -> None:
    assert ramp(Decimal("0.2"), "0", "0.4") == Decimal("0.5")
    assert ramp(Decimal("1"), "0", "0.4") == 1
    assert ramp(Decimal("-1"), "0", "0.4") == 0
    assert ramp(Decimal("0.05"), "0.1", "0") == Decimal("0.5")
    assert ramp(None, "0", "1") is None


def test_weights_must_name_every_component_and_sum_to_100() -> None:
    assert validate_weights(WEIGHTS) == WEIGHTS
    with pytest.raises(ValueError, match="sum to 100"):
        validate_weights({**WEIGHTS, "dilution": 6})
    with pytest.raises(ValueError, match="must name exactly"):
        validate_weights({"revenue_growth": 100})


def test_percentile_is_a_midrank() -> None:
    peers = [Decimal(1), Decimal(2), Decimal(2), Decimal(3)]

    assert percentile(Decimal(1), peers) == 0
    assert percentile(Decimal(2), peers) == Decimal("0.5")
    assert percentile(Decimal(3), peers) == 1


def test_complete_data_without_peers_scores_the_weighted_absolute_values() -> None:
    score = _score({"A": _full("0.5")})["A"]

    assert score.scored
    assert score.total == Decimal("50.00")
    assert score.coverage == 1
    assert score.scoring_version == SCORING_VERSION
    assert all(component.percentile is None for component in score.components)
    assert sum(c.max_points for c in score.components) == 100


def test_peer_percentiles_are_blended_in_when_the_group_is_large_enough() -> None:
    values = {"A": "0.1", "B": "0.2", "C": "0.3", "D": "0.4", "E": "0.5"}

    scores = _score({symbol: _full(v) for symbol, v in values.items()})

    # E: 0.6 * 0.5 + 0.4 * 1 = 0.7 of every component; A: 0.6 * 0.1 + 0.4 * 0 = 0.06.
    assert scores["E"].total == Decimal("70.00")
    assert scores["A"].total == Decimal("6.00")
    assert scores["E"].components[0].percentile == 1


def test_small_peer_groups_use_absolute_thresholds_only() -> None:
    values = {"A": "0.1", "B": "0.2", "C": "0.3", "E": "0.5"}

    scores = _score({symbol: _full(v) for symbol, v in values.items()})

    assert scores["E"].total == Decimal("50.00")
    assert scores["E"].components[0].percentile is None


def test_peer_groups_are_separate_per_theme() -> None:
    values = {"A": "0.1", "B": "0.2", "C": "0.3", "D": "0.4", "E": "0.5", "LONE": "0.5"}
    absolutes = {symbol: _full(v) for symbol, v in values.items()}
    groups = {symbol: "robotics" for symbol in absolutes} | {"LONE": "software"}

    scores = _score(absolutes, groups)

    assert scores["E"].total == Decimal("70.00")
    assert scores["LONE"].total == Decimal("50.00")


def test_low_data_coverage_is_unscored_with_a_reason() -> None:
    values = _full("0.5")
    for name in ("acceleration", "earnings", "fcf", "dilution"):
        values[name] = None

    score = _score({"A": values})["A"]

    assert not score.scored
    assert score.total is None
    assert score.coverage == Decimal("0.55")
    assert score.reason == "weighted data coverage 55% below 70%"


def test_missing_financial_health_is_unscored_even_with_high_coverage() -> None:
    values = _full("0.5")
    values["financial_health"] = None

    score = _score({"A": values})["A"]

    assert not score.scored
    assert score.coverage == Decimal("0.85")
    assert score.reason == "missing required financial_health"


def test_unscored_companies_do_not_move_peer_percentiles() -> None:
    values = {"A": "0.1", "B": "0.2", "C": "0.3", "D": "0.4", "E": "0.5"}
    absolutes = {symbol: _full(v) for symbol, v in values.items()}
    thin = _full("0.9")
    thin["revenue_growth"] = None

    without = _score(absolutes)
    with_thin = _score({**absolutes, "THIN": thin})

    assert {s: without[s].total for s in absolutes} == {s: with_thin[s].total for s in absolutes}


def test_scores_do_not_depend_on_input_order() -> None:
    values = {"A": "0.15", "B": "0.27", "C": "0.33", "D": "0.41", "E": "0.58"}
    forward = {symbol: _full(v) for symbol, v in values.items()}
    backward = dict(reversed(list(forward.items())))

    assert _score(forward) == _score(backward)


def test_losses_still_score_and_turning_profitable_earns_full_earnings_credit() -> None:
    metrics = GrowthMetrics(
        revenue_yoy=Decimal("0.4"),
        operating_margin_change=Decimal("0.05"),
        net_debt=Decimal("-10"),
        flags=["operating_income_turned_positive", "eps_diluted_negative_base"],
    )

    components = absolute_components(metrics)

    assert components["earnings"] == 1
    assert components["financial_health"] == 1
    assert components["revenue_growth"] == 1


def test_negative_free_cash_flow_with_an_improving_margin_earns_partial_credit() -> None:
    metrics = GrowthMetrics(fcf_margin=Decimal("-0.2"), fcf_margin_change=Decimal("0.1"))

    assert absolute_components(metrics)["fcf"] == Decimal("0.5")


def test_net_debt_without_positive_ebitda_scores_no_leverage_credit() -> None:
    metrics = GrowthMetrics(net_debt=Decimal(10), flags=["non_positive_ebitda"])

    assert absolute_components(metrics)["financial_health"] == 0


def test_quality_score_is_separate_and_needs_every_quality_component() -> None:
    complete = score_quality(
        {"profitability": Decimal("0.5"), "fcf": Decimal(1), "financial_health": Decimal(0)}
    )
    partial = score_quality(
        {"profitability": Decimal("0.5"), "fcf": None, "financial_health": Decimal(1)}
    )

    assert complete.score_type == ScoreType.QUALITY
    assert complete.total == Decimal("50.00")
    assert not partial.scored
    assert partial.reason == "missing fcf"


def test_ranks_break_ties_by_coverage_then_symbol() -> None:
    def score(total: str | None, coverage: str) -> CandidateScore:
        return CandidateScore(
            score_type=ScoreType.GROWTH,
            scoring_version=SCORING_VERSION,
            scored=total is not None,
            total=None if total is None else Decimal(total),
            coverage=Decimal(coverage),
        )

    ranks = screening_ranks(
        {
            "A": score("50", "0.8"),
            "C": score("50", "1"),
            "B": score("50", "1"),
            "D": score("60", "0.9"),
            "E": score(None, "0.5"),
        }
    )

    assert ranks == {"D": 1, "B": 2, "C": 3, "A": 4}


def test_config_fingerprint_is_stable_and_changes_with_the_config() -> None:
    assert config_fingerprint({"a": 1, "b": 2}) == config_fingerprint({"b": 2, "a": 1})
    assert config_fingerprint({"a": 1, "b": 2}) != config_fingerprint({"a": 1, "b": 3})
