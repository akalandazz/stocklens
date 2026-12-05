"""Deterministic growth metrics computed from normalized periods. Pure functions, no I/O.

Growth from a zero or negative base is undefined and returns None (with a ``*_negative_base``
flag, plus ``*_turned_positive`` when the latest value is positive) instead of a misleading
percentage. Every value is rounded to six decimal places with banker's rounding, so the same
inputs always give the same stored numbers.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from itertools import pairwise

from discovery.models import FinancialPeriod, GrowthMetrics, NormalizedFinancials
from discovery.normalize import QUARTER_GAP_DAYS

PLACES = Decimal("0.000001")
# How far a period end may be from exactly N years earlier and still count as "N years ago".
YEAR_MATCH_DAYS = 20
# Flags from the annual periods that are carried into the metrics.
_PERIOD_FLAGS = (
    "irregular_period",
    "split_adjusted",
    "acquisition_affected",
    "sec_revenue_mismatch",
)


def growth(current: Decimal | None, prior: Decimal | None) -> Decimal | None:
    if current is None or prior is None or prior <= 0:
        return None
    return current / prior - 1


def cagr(end: Decimal | None, start: Decimal | None, years: int) -> Decimal | None:
    if end is None or start is None or start <= 0 or end <= 0:
        return None
    return (end / start) ** (Decimal(1) / Decimal(years)) - 1


def margin(amount: Decimal | None, revenue: Decimal | None) -> Decimal | None:
    if amount is None or revenue is None or revenue <= 0:
        return None
    return amount / revenue


def free_cash_flow(
    operating_cash_flow: Decimal | None, capital_expenditure: Decimal | None
) -> Decimal | None:
    """Operating cash flow minus capital spending, whatever sign the provider uses for capex."""
    if operating_cash_flow is None or capital_expenditure is None:
        return None
    return operating_cash_flow - abs(capital_expenditure)


def period_before(
    periods: list[FinancialPeriod], period: FinancialPeriod, years: int
) -> FinancialPeriod | None:
    """The period that ended about ``years`` years before ``period``."""
    target = period.period_end - timedelta(days=round(365.25 * years))
    nearby = [p for p in periods if abs((p.period_end - target).days) <= YEAR_MATCH_DAYS]
    return min(nearby, key=lambda p: abs((p.period_end - target).days), default=None)


def calculate_growth_metrics(financials: NormalizedFinancials) -> GrowthMetrics:
    annual, quarterly = financials.annual, financials.quarterly
    flags = list(financials.flags)
    for period in annual:
        flags.extend(flag for flag in period.flags if flag in _PERIOD_FLAGS)
    if not annual:
        return GrowthMetrics(quarterly_periods=len(quarterly), flags=_unique(flags))

    latest = annual[-1]
    prior = period_before(annual, latest, 1)
    base = period_before(annual, latest, 3)

    def prior_value(name: str) -> Decimal | None:
        return getattr(prior, name) if prior is not None else None

    revenue_yoy = growth(latest.revenue, prior_value("revenue"))
    acceleration, acceleration_flag = _acceleration(annual, quarterly, revenue_yoy, prior)
    if acceleration_flag:
        flags.append(acceleration_flag)
    flags += _negative_base_flags("operating_income", latest, prior)
    flags += _negative_base_flags("eps_diluted", latest, prior)

    gross_margin = margin(latest.gross_profit, latest.revenue)
    prior_gross_margin = margin(prior_value("gross_profit"), prior_value("revenue"))
    operating_margin = margin(latest.operating_income, latest.revenue)
    prior_operating_margin = margin(prior_value("operating_income"), prior_value("revenue"))
    fcf = free_cash_flow(latest.operating_cash_flow, latest.capital_expenditure)
    fcf_margin = margin(fcf, latest.revenue)
    prior_fcf = free_cash_flow(
        prior_value("operating_cash_flow"), prior_value("capital_expenditure")
    )
    prior_fcf_margin = margin(prior_fcf, prior_value("revenue"))

    net_debt = _difference(latest.total_debt, latest.cash_and_equivalents)
    net_debt_to_ebitda = None
    if latest.ebitda is not None and latest.ebitda <= 0:
        flags.append("non_positive_ebitda")
    elif net_debt is not None and latest.ebitda is not None:
        net_debt_to_ebitda = net_debt / latest.ebitda
    debt_to_equity = None
    if latest.total_equity is not None and latest.total_equity <= 0:
        flags.append("non_positive_equity")
    elif latest.total_debt is not None and latest.total_equity is not None:
        debt_to_equity = latest.total_debt / latest.total_equity

    return GrowthMetrics(
        latest_period_end=latest.period_end,
        latest_revenue=latest.revenue,
        annual_periods=len(annual),
        quarterly_periods=len(quarterly),
        revenue_yoy=_round(revenue_yoy),
        revenue_cagr_3y=_round(cagr(latest.revenue, base.revenue if base else None, 3)),
        revenue_ttm_yoy=_round(_ttm_growth(quarterly)),
        revenue_acceleration=_round(acceleration),
        operating_income_growth=_round(
            growth(latest.operating_income, prior_value("operating_income"))
        ),
        eps_growth=_round(growth(latest.eps_diluted, prior_value("eps_diluted"))),
        gross_margin=_round(gross_margin),
        gross_margin_change=_round(_difference(gross_margin, prior_gross_margin)),
        operating_margin=_round(operating_margin),
        operating_margin_change=_round(_difference(operating_margin, prior_operating_margin)),
        free_cash_flow=_round(fcf),
        fcf_margin=_round(fcf_margin),
        fcf_margin_change=_round(_difference(fcf_margin, prior_fcf_margin)),
        net_debt=_round(net_debt),
        net_debt_to_ebitda=_round(net_debt_to_ebitda),
        debt_to_equity=_round(debt_to_equity),
        share_dilution=_round(growth(latest.shares_diluted, prior_value("shares_diluted"))),
        growth_consistency=_round(_consistency(annual)),
        flags=_unique(flags),
    )


def _acceleration(
    annual: list[FinancialPeriod],
    quarterly: list[FinancialPeriod],
    revenue_yoy: Decimal | None,
    prior: FinancialPeriod | None,
) -> tuple[Decimal | None, str | None]:
    """Change in revenue growth. With eight quarters: mean YoY growth of the latest two quarters
    minus that of the two before. Otherwise: latest annual YoY minus the previous year's."""
    recent = quarterly[-4:]
    quarter_growth = []
    for quarter in recent:
        year_ago = period_before(quarterly, quarter, 1)
        quarter_growth.append(growth(quarter.revenue, year_ago.revenue if year_ago else None))
    if len(recent) == 4 and None not in quarter_growth:
        q1, q2, q3, q4 = quarter_growth
        return (q3 + q4) / 2 - (q1 + q2) / 2, "acceleration_from_quarters"
    if prior is None or revenue_yoy is None:
        return None, None
    before_prior = period_before(annual, prior, 1)
    prior_yoy = growth(prior.revenue, before_prior.revenue if before_prior else None)
    if prior_yoy is None:
        return None, None
    return revenue_yoy - prior_yoy, "acceleration_from_annual"


def _ttm_growth(quarterly: list[FinancialPeriod]) -> Decimal | None:
    """Trailing-twelve-month revenue against the twelve months before, from eight contiguous
    quarters."""
    window = quarterly[-8:]
    if len(window) < 8 or any(q.revenue is None for q in window):
        return None
    low, high = QUARTER_GAP_DAYS
    if any(not low <= (b.period_end - a.period_end).days <= high for a, b in pairwise(window)):
        return None
    previous = sum((q.revenue for q in window[:4] if q.revenue is not None), Decimal(0))
    current = sum((q.revenue for q in window[4:] if q.revenue is not None), Decimal(0))
    return growth(current, previous)


def _consistency(annual: list[FinancialPeriod]) -> Decimal | None:
    """Share of year-over-year revenue steps that grew. Steps into a period with a large
    acquisition are left out: the growth was bought, not organic. Needs two usable steps."""
    steps: list[bool] = []
    for period in annual:
        prior = period_before(annual, period, 1)
        if prior is None or "acquisition_affected" in period.flags:
            continue
        value = growth(period.revenue, prior.revenue)
        if value is not None:
            steps.append(value > 0)
    if len(steps) < 2:
        return None
    return Decimal(sum(steps)) / Decimal(len(steps))


def _negative_base_flags(
    name: str, latest: FinancialPeriod, prior: FinancialPeriod | None
) -> list[str]:
    current = getattr(latest, name)
    previous = getattr(prior, name) if prior is not None else None
    if current is None or previous is None or previous > 0:
        return []
    flags = [f"{name}_negative_base"]
    if current > 0:
        flags.append(f"{name}_turned_positive")
    return flags


def _difference(a: Decimal | None, b: Decimal | None) -> Decimal | None:
    if a is None or b is None:
        return None
    return a - b


def _round(value: Decimal | None) -> Decimal | None:
    if value is None:
        return None
    return value.quantize(PLACES, rounding=ROUND_HALF_EVEN)


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))
