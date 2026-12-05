from datetime import date
from decimal import Decimal

from fakes import annual_periods, company_statements, quarterly_periods

from discovery.metrics import cagr, calculate_growth_metrics, free_cash_flow, growth
from discovery.models import NormalizedFinancials


def _metrics(annual, quarterly=()):
    return calculate_growth_metrics(
        NormalizedFinancials(symbol="T", annual=list(annual), quarterly=list(quarterly))
    )


def test_revenue_growth_and_three_year_cagr_come_from_annual_revenue() -> None:
    metrics = _metrics(annual_periods([100, 110, 121, 133.1, 146.41]))

    assert metrics.revenue_yoy == Decimal("0.1")
    assert metrics.revenue_cagr_3y == Decimal("0.1")
    assert metrics.latest_revenue == Decimal("146.41")
    assert metrics.annual_periods == 5


def test_growth_from_a_negative_base_is_undefined_and_flagged() -> None:
    metrics = _metrics(
        annual_periods([100, 120], operating_income=[-10, 5], eps_diluted=[-0.5, -0.2])
    )

    assert metrics.operating_income_growth is None
    assert metrics.eps_growth is None
    assert "operating_income_negative_base" in metrics.flags
    assert "operating_income_turned_positive" in metrics.flags
    assert "eps_diluted_negative_base" in metrics.flags
    assert "eps_diluted_turned_positive" not in metrics.flags


def test_helpers_return_none_for_missing_or_non_positive_inputs() -> None:
    assert growth(Decimal(5), None) is None
    assert growth(Decimal(5), Decimal(0)) is None
    assert cagr(Decimal(-5), Decimal(10), 3) is None
    assert cagr(Decimal(5), Decimal(-10), 3) is None
    assert free_cash_flow(Decimal(100), None) is None


def test_free_cash_flow_ignores_the_sign_convention_of_capex() -> None:
    assert free_cash_flow(Decimal(100), Decimal(-20)) == Decimal(80)
    assert free_cash_flow(Decimal(100), Decimal(20)) == Decimal(80)


def test_missing_line_items_stay_missing() -> None:
    metrics = _metrics(annual_periods([100, 120]))

    assert metrics.revenue_yoy == Decimal("0.2")
    assert metrics.revenue_cagr_3y is None
    assert metrics.gross_margin is None
    assert metrics.free_cash_flow is None
    assert metrics.net_debt is None
    assert metrics.share_dilution is None
    assert metrics.growth_consistency is None


def test_negative_free_cash_flow_is_reported_with_its_trend() -> None:
    metrics = _metrics(
        annual_periods([100, 200], operating_cash_flow=[-30, -10], capital_expenditure=[-10, -10])
    )

    assert metrics.free_cash_flow == Decimal(-20)
    assert metrics.fcf_margin == Decimal("-0.1")
    assert metrics.fcf_margin_change == Decimal("0.3")


def test_margins_and_their_change() -> None:
    metrics = _metrics(
        annual_periods([100, 200], gross_profit=[50, 120], operating_income=[10, 30])
    )

    assert metrics.gross_margin == Decimal("0.6")
    assert metrics.gross_margin_change == Decimal("0.1")
    assert metrics.operating_margin == Decimal("0.15")
    assert metrics.operating_margin_change == Decimal("0.05")


def test_leverage_and_dilution() -> None:
    metrics = _metrics(
        annual_periods(
            [100, 100],
            ebitda=[20, 20],
            total_debt=[100, 100],
            cash_and_equivalents=[20, 20],
            total_equity=[200, 200],
            shares_diluted=[100, 104],
        )
    )

    assert metrics.net_debt == Decimal(80)
    assert metrics.net_debt_to_ebitda == Decimal(4)
    assert metrics.debt_to_equity == Decimal("0.5")
    assert metrics.share_dilution == Decimal("0.04")


def test_non_positive_ebitda_and_equity_are_flagged_instead_of_divided() -> None:
    metrics = _metrics(
        annual_periods(
            [100, 100],
            ebitda=[-5, -5],
            total_debt=[50, 50],
            cash_and_equivalents=[10, 10],
            total_equity=[-1, -1],
        )
    )

    assert metrics.net_debt == Decimal(40)
    assert metrics.net_debt_to_ebitda is None
    assert metrics.debt_to_equity is None
    assert {"non_positive_ebitda", "non_positive_equity"} <= set(metrics.flags)


def test_acceleration_and_ttm_growth_come_from_eight_quarters() -> None:
    quarters = quarterly_periods([100] * 4 + [110, 110, 130, 130], last=date(2025, 12, 31))

    metrics = _metrics(annual_periods([400, 480]), quarters)

    assert metrics.revenue_acceleration == Decimal("0.2")
    assert metrics.revenue_ttm_yoy == Decimal("0.2")
    assert "acceleration_from_quarters" in metrics.flags


def test_acceleration_falls_back_to_annual_growth_without_quarters() -> None:
    metrics = _metrics(annual_periods([100, 110, 132]))

    assert metrics.revenue_acceleration == Decimal("0.1")
    assert "acceleration_from_annual" in metrics.flags


def test_ttm_growth_needs_eight_contiguous_quarters() -> None:
    gapped = quarterly_periods([100] * 9, last=date(2025, 12, 31))
    del gapped[4]
    seven = quarterly_periods([100] * 7, last=date(2025, 12, 31))

    assert _metrics(annual_periods([1, 1]), gapped).revenue_ttm_yoy is None
    assert _metrics(annual_periods([1, 1]), seven).revenue_ttm_yoy is None


def test_consistency_leaves_out_years_shaped_by_acquisitions() -> None:
    periods = annual_periods([100, 110, 90, 120, 130])
    assert _metrics(periods).growth_consistency == Decimal("0.75")

    periods[2].flags.append("acquisition_affected")
    metrics = _metrics(periods)

    assert metrics.growth_consistency == Decimal(1)
    assert "acquisition_affected" in metrics.flags


def test_no_annual_periods_gives_empty_metrics() -> None:
    metrics = _metrics([])

    assert metrics.latest_revenue is None
    assert metrics.annual_periods == 0


def test_metrics_are_deterministic_and_rounded() -> None:
    statements = company_statements("A", as_of=date(2026, 6, 30), growth=0.237)
    financials = NormalizedFinancials(
        symbol="A", annual=statements.annual, quarterly=statements.quarterly
    )

    first = calculate_growth_metrics(financials)
    second = calculate_growth_metrics(financials)

    assert first == second
    assert first.revenue_cagr_3y is not None
    assert first.revenue_cagr_3y.as_tuple().exponent == -6
