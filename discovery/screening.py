"""Hard eligibility filters and soft growth preferences. Pure functions, no I/O.

Hard filters reject a company and record why. Soft preferences never reject: they are
recorded as True/False (None when the data is missing) next to the score. Negative earnings
or free cash flow are never a hard filter, so early-stage growers stay in the screen.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from discovery.models import (
    CompanyProfile,
    GrowthMetrics,
    MarketData,
    NormalizedFinancials,
    RejectionReason,
    Theme,
)

# A margin may slip by up to one percentage point and still count as stable.
STABLE_MARGIN_TOLERANCE = Decimal("-0.01")


def match_themes(
    themes: list[Theme], memberships: dict[str, str], symbol: str, description: str | None
) -> dict[str, str]:
    """Keep the themes from discovery whose keyword test the profile passes. A configured
    symbol always stays; a theme without keywords keeps every listed company."""
    text = (description or "").lower()
    matched: dict[str, str] = {}
    for theme in themes:
        reason = memberships.get(theme.name)
        if reason is None:
            continue
        if symbol in theme.include_symbols or not theme.description_keywords:
            matched[theme.name] = reason
            continue
        keyword = _first_keyword(theme.description_keywords, text)
        if keyword is not None:
            matched[theme.name] = f"{reason}; description mentions '{keyword}'"
    return matched


def _first_keyword(keywords: list[str], text: str) -> str | None:
    for keyword in keywords:
        if re.search(rf"\b{re.escape(keyword.lower())}\b", text):
            return keyword
    return None


def screen_universe(
    profile: CompanyProfile,
    market: MarketData,
    themes: dict[str, str],
    *,
    exchanges: list[str],
    min_market_cap: Decimal,
    min_avg_dollar_volume: Decimal,
) -> list[RejectionReason]:
    reasons: list[RejectionReason] = []
    allowed = {exchange.upper() for exchange in exchanges}
    if (profile.exchange or "").upper() not in allowed:
        reasons.append(
            RejectionReason(
                code="exchange_not_allowed",
                detail=f"Listed on {profile.exchange or 'an unknown exchange'}",
            )
        )
    if market.market_cap is None:
        reasons.append(RejectionReason(code="market_cap_unavailable", detail="No market cap"))
    elif market.market_cap < min_market_cap:
        reasons.append(
            RejectionReason(
                code="market_cap_below_minimum",
                detail=f"Market cap {market.market_cap} below {min_market_cap}",
            )
        )
    dollar_volume = market.average_dollar_volume
    if dollar_volume is None:
        reasons.append(
            RejectionReason(code="liquidity_unavailable", detail="No price or average volume")
        )
    elif dollar_volume < min_avg_dollar_volume:
        reasons.append(
            RejectionReason(
                code="avg_dollar_volume_below_minimum",
                detail=f"Average daily dollar volume {dollar_volume:.0f} below "
                f"{min_avg_dollar_volume}",
            )
        )
    if not themes:
        reasons.append(
            RejectionReason(code="no_theme_match", detail="Description matches no theme keyword")
        )
    return reasons


def screen_fundamentals(
    financials: NormalizedFinancials,
    *,
    as_of: date,
    min_history_years: int,
    max_filing_age_days: int,
) -> list[RejectionReason]:
    reasons: list[RejectionReason] = []
    usable = [period for period in financials.annual if period.revenue is not None]
    if len(usable) < min_history_years:
        reasons.append(
            RejectionReason(
                code="insufficient_history",
                detail=f"{len(usable)} annual periods with revenue; {min_history_years} required",
            )
        )
    latest_revenue = financials.annual[-1].revenue if financials.annual else None
    if latest_revenue is None or latest_revenue <= 0:
        reasons.append(
            RejectionReason(
                code="non_positive_revenue",
                detail="Latest annual revenue is missing or not positive",
            )
        )
    if financials.latest_filing_date is None:
        reasons.append(
            RejectionReason(code="filing_date_unavailable", detail="No filing date reported")
        )
    else:
        age = (as_of - financials.latest_filing_date).days
        if age > max_filing_age_days:
            reasons.append(
                RejectionReason(
                    code="stale_filings",
                    detail=f"Latest filing is {age} days old; limit {max_filing_age_days}",
                )
            )
    return reasons


def growth_preferences(
    metrics: GrowthMetrics,
    *,
    revenue_yoy_min: Decimal,
    revenue_cagr_min: Decimal,
    max_dilution: Decimal,
    max_net_debt_to_ebitda: Decimal,
) -> dict[str, bool | None]:
    dilution = metrics.share_dilution
    return {
        "revenue_yoy": _at_least(metrics.revenue_yoy, revenue_yoy_min),
        "revenue_cagr_3y": _at_least(metrics.revenue_cagr_3y, revenue_cagr_min),
        "margins_stable_or_improving": _margins_stable(metrics),
        "fcf_positive_or_improving": _fcf_ok(metrics),
        "manageable_debt": _debt_ok(metrics, max_net_debt_to_ebitda),
        "low_dilution": None if dilution is None else dilution < max_dilution,
    }


def _at_least(value: Decimal | None, minimum: Decimal) -> bool | None:
    return None if value is None else value >= minimum


def _margins_stable(metrics: GrowthMetrics) -> bool | None:
    changes = [
        change
        for change in (metrics.gross_margin_change, metrics.operating_margin_change)
        if change is not None
    ]
    if not changes:
        return None
    return all(change >= STABLE_MARGIN_TOLERANCE for change in changes)


def _fcf_ok(metrics: GrowthMetrics) -> bool | None:
    if metrics.free_cash_flow is None and metrics.fcf_margin_change is None:
        return None
    positive = metrics.free_cash_flow is not None and metrics.free_cash_flow > 0
    improving = metrics.fcf_margin_change is not None and metrics.fcf_margin_change > 0
    return positive or improving


def _debt_ok(metrics: GrowthMetrics, max_net_debt_to_ebitda: Decimal) -> bool | None:
    if metrics.net_debt is None:
        return None
    if metrics.net_debt <= 0:
        return True
    if metrics.net_debt_to_ebitda is not None:
        return metrics.net_debt_to_ebitda <= max_net_debt_to_ebitda
    # Net debt with no positive EBITDA to service it.
    return False if "non_positive_ebitda" in metrics.flags else None
