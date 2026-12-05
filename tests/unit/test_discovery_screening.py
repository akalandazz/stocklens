from datetime import date
from decimal import Decimal

from fakes import FAKE_PROVENANCE, annual_periods

from discovery.models import (
    CompanyProfile,
    GrowthMetrics,
    MarketData,
    NormalizedFinancials,
    Theme,
)
from discovery.screening import (
    growth_preferences,
    match_themes,
    screen_fundamentals,
    screen_universe,
)

THEMES = [
    Theme(name="robotics", industries=["Machinery"], description_keywords=["robot", "AI"]),
    Theme(name="broad", industries=["Software"]),
    Theme(
        name="seeded",
        industries=["Devices"],
        description_keywords=["nothing matches"],
        include_symbols=["seed"],
    ),
]
EXCHANGES = ["NYSE", "NASDAQ"]
PREFERENCES = {
    "revenue_yoy_min": Decimal("0.1"),
    "revenue_cagr_min": Decimal("0.1"),
    "max_dilution": Decimal("0.05"),
    "max_net_debt_to_ebitda": Decimal(3),
}


def _profile(exchange: str | None = "NASDAQ") -> CompanyProfile:
    return CompanyProfile(symbol="A", name="A", exchange=exchange, provenance=FAKE_PROVENANCE)


def _market(**values) -> MarketData:
    defaults = {"market_cap": "5e9", "price": "50", "average_volume": "1000000"}
    fields = {k: None if v is None else Decimal(v) for k, v in {**defaults, **values}.items()}
    return MarketData(symbol="A", provenance=FAKE_PROVENANCE, **fields)


def _universe_codes(profile, market, themes=None) -> list[str]:
    reasons = screen_universe(
        profile,
        market,
        {"robotics": "listed"} if themes is None else themes,
        exchanges=EXCHANGES,
        min_market_cap=Decimal("3e8"),
        min_avg_dollar_volume=Decimal("1e6"),
    )
    return [reason.code for reason in reasons]


def test_theme_keywords_match_whole_words_only() -> None:
    memberships = {"robotics": "listed"}

    assert match_themes(THEMES, memberships, "A", "Management said results were fine.") == {}
    matched = match_themes(THEMES, memberships, "A", "An AI platform for factories.")
    assert matched == {"robotics": "listed; description mentions 'AI'"}


def test_configured_symbols_and_keywordless_themes_always_match_in_config_order() -> None:
    memberships = {"seeded": "configured symbol", "broad": "listed"}

    result = match_themes(THEMES, memberships, "SEED", None)

    assert list(result) == ["broad", "seeded"]


def test_a_liquid_listed_company_passes_the_universe_filters() -> None:
    assert _universe_codes(_profile(), _market()) == []


def test_universe_filters_record_every_failed_rule() -> None:
    codes = _universe_codes(
        _profile("OTC"),
        _market(market_cap="1e8", price="1", average_volume="1000"),
        themes={},
    )

    assert codes == [
        "exchange_not_allowed",
        "market_cap_below_minimum",
        "avg_dollar_volume_below_minimum",
        "no_theme_match",
    ]


def test_missing_market_data_is_a_rejection_reason() -> None:
    codes = _universe_codes(_profile(None), _market(market_cap=None, average_volume=None))

    assert codes == ["exchange_not_allowed", "market_cap_unavailable", "liquidity_unavailable"]


def test_fundamental_filters_reject_short_history_negative_revenue_and_stale_filings() -> None:
    financials = NormalizedFinancials(
        symbol="A", annual=annual_periods([100, -5]), latest_filing_date=date(2025, 1, 1)
    )

    reasons = screen_fundamentals(
        financials, as_of=date(2026, 1, 1), min_history_years=3, max_filing_age_days=200
    )

    assert [r.code for r in reasons] == [
        "insufficient_history",
        "non_positive_revenue",
        "stale_filings",
    ]


def test_missing_filing_date_is_rejected() -> None:
    financials = NormalizedFinancials(symbol="A", annual=annual_periods([1, 2, 3]))

    reasons = screen_fundamentals(
        financials, as_of=date(2026, 1, 1), min_history_years=3, max_filing_age_days=200
    )

    assert [r.code for r in reasons] == ["filing_date_unavailable"]


def test_losses_and_cash_burn_do_not_fail_the_hard_filters() -> None:
    financials = NormalizedFinancials(
        symbol="EARLY",
        annual=annual_periods(
            [100, 150, 220],
            operating_income=[-50, -40, -20],
            operating_cash_flow=[-30, -20, -5],
            capital_expenditure=[-5, -5, -5],
        ),
        latest_filing_date=date(2025, 12, 1),
    )

    reasons = screen_fundamentals(
        financials, as_of=date(2026, 1, 1), min_history_years=3, max_filing_age_days=200
    )

    assert reasons == []


def test_growth_preferences_are_recorded_as_flags() -> None:
    metrics = GrowthMetrics(
        revenue_yoy=Decimal("0.25"),
        revenue_cagr_3y=Decimal("0.05"),
        gross_margin_change=Decimal("0.02"),
        operating_margin_change=Decimal("-0.005"),
        free_cash_flow=Decimal("-10"),
        fcf_margin_change=Decimal("0.05"),
        net_debt=Decimal("-100"),
        share_dilution=Decimal("0.08"),
    )

    assert growth_preferences(metrics, **PREFERENCES) == {
        "revenue_yoy": True,
        "revenue_cagr_3y": False,
        "margins_stable_or_improving": True,
        "fcf_positive_or_improving": True,
        "manageable_debt": True,
        "low_dilution": False,
    }


def test_unknown_preferences_are_none() -> None:
    assert set(growth_preferences(GrowthMetrics(), **PREFERENCES).values()) == {None}


def test_debt_is_manageable_only_with_earnings_to_service_it() -> None:
    def debt_ok(**values) -> bool | None:
        return growth_preferences(GrowthMetrics(**values), **PREFERENCES)["manageable_debt"]

    assert debt_ok(net_debt=Decimal(10), net_debt_to_ebitda=Decimal(2)) is True
    assert debt_ok(net_debt=Decimal(10), net_debt_to_ebitda=Decimal(4)) is False
    assert debt_ok(net_debt=Decimal(10), flags=["non_positive_ebitda"]) is False
    assert debt_ok(net_debt=Decimal(10)) is None
