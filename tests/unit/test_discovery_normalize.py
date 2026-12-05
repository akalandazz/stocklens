from datetime import date
from decimal import Decimal

from fakes import annual_periods, make_period

from discovery.models import FinancialStatements
from discovery.normalize import normalize_financials, split_ratio


def _normalize(annual, quarterly=(), verification=None):
    return normalize_financials(
        FinancialStatements(symbol="T", annual=list(annual), quarterly=list(quarterly)),
        verification,
        acquisition_revenue_ratio=Decimal("0.10"),
        verification_tolerance=Decimal("0.02"),
    )


def test_periods_are_sorted_and_a_restatement_replaces_the_original() -> None:
    original = make_period(date(2024, 12, 31), filing_date=date(2025, 2, 1), revenue=100)
    restated = make_period(date(2024, 12, 31), filing_date=date(2025, 6, 1), revenue=105)
    earlier = make_period(date(2023, 12, 31), revenue=90)

    result = _normalize([restated, earlier, original])

    assert [p.period_end for p in result.annual] == [date(2023, 12, 31), date(2024, 12, 31)]
    assert result.annual[1].revenue == Decimal(105)
    assert result.latest_filing_date == date(2025, 6, 1)


def test_a_two_for_one_split_restates_earlier_shares_and_eps() -> None:
    periods = annual_periods(
        [100, 110, 120], shares_diluted=[100, 100, 200], eps_diluted=[2, 2.2, 1.2]
    )

    result = _normalize(periods)

    assert [p.shares_diluted for p in result.annual] == [200, 200, 200]
    assert [p.eps_diluted for p in result.annual] == [1, Decimal("1.1"), Decimal("1.2")]
    assert [("split_adjusted" in p.flags) for p in result.annual] == [True, True, False]
    # The caller's periods are not modified.
    assert periods[0].shares_diluted == 100
    assert periods[0].flags == []


def test_split_ratios_cover_reverse_splits_and_ignore_ordinary_changes() -> None:
    assert split_ratio(Decimal(1000), Decimal(100)) == Decimal("0.1")
    assert split_ratio(Decimal(100), Decimal(201)) == Decimal(2)
    assert split_ratio(Decimal(100), Decimal(105)) is None
    assert split_ratio(None, Decimal(100)) is None
    assert split_ratio(Decimal(0), Decimal(100)) is None


def test_large_acquisitions_are_flagged() -> None:
    periods = annual_periods([100, 200, 200], acquisitions=[-5, -50, 40])

    result = _normalize(periods)

    assert [("acquisition_affected" in p.flags) for p in result.annual] == [False, True, False]


def test_irregular_period_gaps_are_flagged() -> None:
    periods = [
        make_period(date(2023, 12, 31), revenue=1),
        make_period(date(2024, 6, 30), revenue=1),
        make_period(date(2025, 6, 30), revenue=1),
    ]

    result = _normalize(periods)

    assert [("irregular_period" in p.flags) for p in result.annual] == [False, True, False]


def test_revenue_is_checked_against_the_verification_provider() -> None:
    sec = FinancialStatements(
        symbol="T",
        annual=[
            make_period(date(2021, 12, 31), provider="sec", revenue=101),
            make_period(date(2022, 12, 28), provider="sec", revenue=150),
        ],
    )

    result = _normalize(annual_periods([100, 200, 300]), verification=sec)

    flags = [p.flags for p in result.annual]
    assert flags == [["sec_verified"], ["sec_revenue_mismatch"], ["sec_unverified"]]
    assert len(result.verification_annual) == 2
    assert "verification_unavailable" not in result.flags


def test_missing_verification_quarters_and_currency_mixes_are_flagged() -> None:
    periods = annual_periods([100, 200])
    periods[1].currency = "EUR"

    result = _normalize(periods)

    assert {"verification_unavailable", "quarterly_unavailable", "mixed_currency"} <= set(
        result.flags
    )


def test_non_usd_reporting_is_flagged() -> None:
    periods = annual_periods([100, 200])
    for period in periods:
        period.currency = "EUR"

    assert "non_usd_reporting" in _normalize(periods).flags
