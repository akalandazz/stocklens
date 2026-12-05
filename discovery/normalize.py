"""Turn provider statements into comparable periods. Pure functions, no I/O.

What is handled, and how:
- Duplicates: one period per period end; the latest filing wins (restatements).
- Inconsistent periods: a gap between consecutive periods outside the expected length (a fiscal
  year change, a missing quarter) flags the later period ``irregular_period``.
- Stock splits: a jump in diluted share count that matches a common split ratio (2:1 ... 20:1, or
  the reverse) is treated as a split; earlier periods' shares and EPS are restated to the new
  basis and flagged ``split_adjusted``. Providers that already restate history show no jump, so
  nothing changes. A share issuance that exactly doubles the count would be misread as a split.
- Acquisitions: cash spent on acquisitions above ``acquisition_revenue_ratio`` of the period's
  revenue flags the period ``acquisition_affected``. Organic growth is not estimated.
- Verification: each primary annual period is matched to the verification provider's period
  with the same end date (within a few days); revenue within ``verification_tolerance`` flags
  it ``sec_verified``, otherwise ``sec_revenue_mismatch``; no match is ``sec_unverified``.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from itertools import pairwise

from discovery.models import FinancialPeriod, FinancialStatements, NormalizedFinancials

ANNUAL_GAP_DAYS = (350, 380)
QUARTER_GAP_DAYS = (80, 100)
SPLIT_RATIOS = tuple(Decimal(n) for n in (2, 3, 4, 5, 8, 10, 15, 20))
SPLIT_TOLERANCE = Decimal("0.03")
VERIFICATION_MATCH_DAYS = 10


def normalize_financials(
    statements: FinancialStatements,
    verification: FinancialStatements | None,
    *,
    acquisition_revenue_ratio: Decimal,
    verification_tolerance: Decimal,
) -> NormalizedFinancials:
    annual = _prepare(statements.annual, ANNUAL_GAP_DAYS, acquisition_revenue_ratio)
    quarterly = _prepare(statements.quarterly, QUARTER_GAP_DAYS, acquisition_revenue_ratio)
    flags: list[str] = []
    if not quarterly:
        flags.append("quarterly_unavailable")
    currencies = {period.currency for period in annual + quarterly if period.currency}
    if len(currencies) > 1:
        flags.append("mixed_currency")
    elif currencies and currencies != {"USD"}:
        flags.append("non_usd_reporting")

    verification_annual: list[FinancialPeriod] = []
    if verification is None:
        flags.append("verification_unavailable")
    else:
        verification_annual = _dedupe_sorted(verification.annual)
        _verify(annual, verification_annual, verification_tolerance)

    filing_dates = [
        period.filing_date
        for period in annual + quarterly + verification_annual
        if period.filing_date is not None
    ]
    return NormalizedFinancials(
        symbol=statements.symbol,
        annual=annual,
        quarterly=quarterly,
        verification_annual=verification_annual,
        latest_filing_date=max(filing_dates, default=None),
        flags=flags,
    )


def split_ratio(earlier_shares: Decimal | None, later_shares: Decimal | None) -> Decimal | None:
    """The split between two consecutive share counts (2 for a 2:1 split, 1/10 for a 1:10
    reverse split), or None when the change does not look like a split."""
    if earlier_shares is None or later_shares is None:
        return None
    if earlier_shares <= 0 or later_shares <= 0:
        return None
    change = later_shares / earlier_shares
    for ratio in SPLIT_RATIOS:
        if abs(change / ratio - 1) <= SPLIT_TOLERANCE:
            return ratio
        if abs(change * ratio - 1) <= SPLIT_TOLERANCE:
            return 1 / ratio
    return None


def _prepare(
    periods: list[FinancialPeriod], gap_days: tuple[int, int], acquisition_ratio: Decimal
) -> list[FinancialPeriod]:
    prepared = _dedupe_sorted(periods)
    _flag_irregular(prepared, gap_days)
    _adjust_splits(prepared)
    _flag_acquisitions(prepared, acquisition_ratio)
    return prepared


def _dedupe_sorted(periods: list[FinancialPeriod]) -> list[FinancialPeriod]:
    """Copies, oldest first, one per period end (the latest filing wins)."""
    by_end: dict[date, FinancialPeriod] = {}
    for period in periods:
        current = by_end.get(period.period_end)
        if current is None or (period.filing_date or date.min) > (current.filing_date or date.min):
            by_end[period.period_end] = period
    return [by_end[end].model_copy(deep=True) for end in sorted(by_end)]


def _flag_irregular(periods: list[FinancialPeriod], gap_days: tuple[int, int]) -> None:
    low, high = gap_days
    for earlier, later in pairwise(periods):
        gap = (later.period_end - earlier.period_end).days
        if not low <= gap <= high:
            _flag(later, "irregular_period")


def _adjust_splits(periods: list[FinancialPeriod]) -> None:
    # Ratios are computed from the raw counts first, then applied cumulatively from the most
    # recent period backwards so every period ends up on the latest share basis.
    ratios = [split_ratio(a.shares_diluted, b.shares_diluted) for a, b in pairwise(periods)]
    cumulative = Decimal(1)
    for index in range(len(ratios) - 1, -1, -1):
        ratio = ratios[index]
        if ratio is not None:
            cumulative *= ratio
        if cumulative == 1:
            continue
        period = periods[index]
        if period.shares_diluted is not None:
            period.shares_diluted *= cumulative
        if period.eps_diluted is not None:
            period.eps_diluted /= cumulative
        _flag(period, "split_adjusted")


def _flag_acquisitions(periods: list[FinancialPeriod], ratio: Decimal) -> None:
    for period in periods:
        spent, revenue = period.acquisitions, period.revenue
        # Negative is cash paid out; positive amounts are divestiture proceeds.
        if spent is None or revenue is None or revenue <= 0 or spent >= 0:
            continue
        if -spent / revenue > ratio:
            _flag(period, "acquisition_affected")


def _verify(
    primary: list[FinancialPeriod], reference: list[FinancialPeriod], tolerance: Decimal
) -> None:
    for period in primary:
        match = _closest(period.period_end, reference)
        if period.revenue is None or match is None or not match.revenue:
            _flag(period, "sec_unverified")
            continue
        difference = abs(period.revenue - match.revenue) / abs(match.revenue)
        _flag(period, "sec_verified" if difference <= tolerance else "sec_revenue_mismatch")


def _closest(end: date, periods: list[FinancialPeriod]) -> FinancialPeriod | None:
    nearby = [p for p in periods if abs((p.period_end - end).days) <= VERIFICATION_MATCH_DAYS]
    return min(nearby, key=lambda p: abs((p.period_end - end).days), default=None)


def _flag(period: FinancialPeriod, flag: str) -> None:
    if flag not in period.flags:
        period.flags.append(flag)
