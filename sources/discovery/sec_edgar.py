"""SEC EDGAR XBRL company facts, used to verify the primary provider's annual figures and
filing dates. Annual (10-K) revenue, operating income and net income only; quarterly
figures are not read, because 10-Q cash-flow facts are year-to-date and need more care.

SEC fair-access rules require a User-Agent with contact details and at most ten requests per
second; one-at-a-time requests stay well under that. The ticker-to-CIK map is downloaded once
per client (one run).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import httpx

from discovery.interfaces import FinancialDataProvider
from discovery.models import FinancialPeriod, FinancialStatements, PeriodType, Provenance
from discovery.normalize import ANNUAL_GAP_DAYS
from sources.discovery.common import ProviderError, get_json, to_date, to_decimal

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
# Filers report revenue under different tags; earlier tags win for the same period.
REVENUE_TAGS = (
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "Revenues",
    "SalesRevenueNet",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
)
ANNUAL_FORMS = frozenset({"10-K", "10-K/A"})

_Facts = dict[date, tuple[Decimal, date | None]]


class SecEdgarClient(FinancialDataProvider):
    provider = "sec"

    def __init__(
        self,
        user_agent: str,
        *,
        timeout_seconds: float,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not user_agent.strip():
            raise ValueError("SEC requests need a User-Agent with contact details")
        self._headers = {"User-Agent": user_agent, "Accept": "application/json"}
        self._timeout = timeout_seconds
        self._transport = transport
        self._ciks: dict[str, str] | None = None

    def get_financials(
        self, symbol: str, *, annual_periods: int, quarterly_periods: int
    ) -> FinancialStatements:
        cik = self._cik(symbol)
        data, provenance = self._get(FACTS_URL.format(cik=cik))
        facts = data.get("facts", {}).get("us-gaap", {}) if isinstance(data, dict) else {}
        revenue = _annual_facts(facts, REVENUE_TAGS)
        operating_income = _annual_facts(facts, ("OperatingIncomeLoss",))
        net_income = _annual_facts(facts, ("NetIncomeLoss",))
        periods = [
            FinancialPeriod(
                period_type=PeriodType.ANNUAL,
                fiscal_period="FY",
                period_end=end,
                filing_date=revenue[end][1],
                currency="USD",
                revenue=revenue[end][0],
                operating_income=_value(operating_income, end),
                net_income=_value(net_income, end),
                provenance=provenance,
            )
            for end in sorted(revenue)[-annual_periods:]
        ]
        issues = [] if periods else [f"SEC company facts have no annual revenue for {symbol}"]
        return FinancialStatements(symbol=symbol, annual=periods, issues=issues)

    def _cik(self, symbol: str) -> str:
        if self._ciks is None:
            data, _ = self._get(TICKERS_URL)
            entries = data.values() if isinstance(data, dict) else []
            self._ciks = {
                str(entry.get("ticker", "")).upper(): f"{int(entry['cik_str']):010d}"
                for entry in entries
                if isinstance(entry, dict) and str(entry.get("cik_str", "")).isdigit()
            }
        cik = self._ciks.get(symbol.upper())
        if cik is None:
            raise ProviderError(f"SEC has no CIK for {symbol}")
        return cik

    def _get(self, url: str) -> tuple[Any, Provenance]:
        return get_json(
            url,
            provider=self.provider,
            timeout_seconds=self._timeout,
            headers=self._headers,
            transport=self._transport,
        )


def _annual_facts(facts: dict[str, Any], tags: tuple[str, ...]) -> _Facts:
    """Full-year values from 10-K filings by period end. For each period the latest filing
    wins (it carries any restatement); a higher-priority tag wins over a lower one."""
    low, high = ANNUAL_GAP_DAYS
    result: _Facts = {}
    for tag in tags:
        entries = facts.get(tag, {}).get("units", {}).get("USD", [])
        best: _Facts = {}
        for item in entries if isinstance(entries, list) else []:
            if not isinstance(item, dict) or item.get("form") not in ANNUAL_FORMS:
                continue
            start, end = to_date(item.get("start")), to_date(item.get("end"))
            value = to_decimal(item.get("val"))
            if start is None or end is None or value is None:
                continue
            if not low <= (end - start).days <= high:
                continue
            filed = to_date(item.get("filed"))
            current = best.get(end)
            if current is None or (filed or date.min) > (current[1] or date.min):
                best[end] = (value, filed)
        for end, entry in best.items():
            result.setdefault(end, entry)
    return result


def _value(facts: _Facts, end: date) -> Decimal | None:
    entry = facts.get(end)
    return entry[0] if entry else None
