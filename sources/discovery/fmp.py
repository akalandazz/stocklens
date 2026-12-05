"""Financial Modeling Prep (stable API): universe screener, company profiles, market data and
financial statements.

One request per call, no retries. The profile endpoint serves both ``get_profile`` and
``get_market_data``, so each symbol's profile is fetched once per client (one run) and reused.
If the API plan does not include quarterly statements, the statements come back with an issue
and no quarters instead of failing the company.
"""

from __future__ import annotations

from typing import Any

import httpx

from discovery.interfaces import (
    CompanyUniverseProvider,
    FinancialDataProvider,
    MarketDataProvider,
)
from discovery.models import (
    CompanyListing,
    CompanyProfile,
    FinancialPeriod,
    FinancialStatements,
    MarketData,
    PeriodType,
    Provenance,
    UniverseQuery,
)
from sources.discovery.common import (
    ProviderError,
    get_json,
    rows,
    to_date,
    to_decimal,
    to_int,
    to_text,
)

DEFAULT_BASE_URL = "https://financialmodelingprep.com/stable"


class FmpClient(CompanyUniverseProvider, MarketDataProvider, FinancialDataProvider):
    provider = "fmp"

    def __init__(
        self,
        api_key: str,
        *,
        timeout_seconds: float,
        base_url: str = DEFAULT_BASE_URL,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key.strip():
            raise ValueError("FMP API key is empty")
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._transport = transport
        self._profiles: dict[str, tuple[dict[str, Any], Provenance]] = {}

    def list_companies(self, query: UniverseQuery) -> list[CompanyListing]:
        # The screener takes one industry (or sector) per request. An industry implies its
        # sector, so sectors are queried only for themes without industries.
        filters: list[dict[str, str]] = [{"industry": i} for i in query.industries] or [
            {"sector": s} for s in query.sectors
        ]
        listings: list[CompanyListing] = []
        seen: set[str] = set()
        for criteria in filters:
            data, provenance = self._get(
                "company-screener",
                {
                    **criteria,
                    "exchange": ",".join(query.exchanges),
                    "marketCapMoreThan": str(int(query.min_market_cap)),
                    "isEtf": "false",
                    "isFund": "false",
                    "isActivelyTrading": "true",
                    "limit": str(query.limit),
                },
            )
            for row in rows(data):
                symbol = (to_text(row.get("symbol")) or "").upper()
                if not symbol or symbol in seen or row.get("isEtf") or row.get("isFund"):
                    continue
                seen.add(symbol)
                listings.append(
                    CompanyListing(
                        symbol=symbol,
                        name=to_text(row.get("companyName")) or symbol,
                        exchange=to_text(row.get("exchangeShortName") or row.get("exchange")),
                        sector=to_text(row.get("sector")),
                        industry=to_text(row.get("industry")),
                        market_cap=to_decimal(row.get("marketCap")),
                        provenance=provenance,
                    )
                )
        return listings

    def get_profile(self, symbol: str) -> CompanyProfile:
        row, provenance = self._profile(symbol)
        return CompanyProfile(
            symbol=symbol,
            name=to_text(row.get("companyName")) or symbol,
            exchange=to_text(row.get("exchangeShortName") or row.get("exchange")),
            sector=to_text(row.get("sector")),
            industry=to_text(row.get("industry")),
            description=to_text(row.get("description")),
            cik=to_text(row.get("cik")),
            country=to_text(row.get("country")),
            currency=to_text(row.get("currency")),
            provenance=provenance,
        )

    def get_market_data(self, symbol: str) -> MarketData:
        row, provenance = self._profile(symbol)
        return MarketData(
            symbol=symbol,
            price=to_decimal(row.get("price")),
            market_cap=to_decimal(row.get("marketCap", row.get("mktCap"))),
            average_volume=to_decimal(row.get("averageVolume", row.get("volAvg"))),
            currency=to_text(row.get("currency")),
            provenance=provenance,
        )

    def get_financials(
        self, symbol: str, *, annual_periods: int, quarterly_periods: int
    ) -> FinancialStatements:
        annual = self._periods(symbol, PeriodType.ANNUAL, annual_periods)
        issues: list[str] = []
        if not annual:
            issues.append("FMP returned no annual statements")
        quarterly: list[FinancialPeriod] = []
        if quarterly_periods > 0:
            try:
                quarterly = self._periods(symbol, PeriodType.QUARTER, quarterly_periods)
            except ProviderError as exc:
                issues.append(f"Quarterly statements unavailable: {exc}")
        return FinancialStatements(symbol=symbol, annual=annual, quarterly=quarterly, issues=issues)

    def _profile(self, symbol: str) -> tuple[dict[str, Any], Provenance]:
        if symbol not in self._profiles:
            data, provenance = self._get("profile", {"symbol": symbol})
            found = rows(data)
            if not found:
                raise ProviderError(f"FMP has no profile for {symbol}")
            self._profiles[symbol] = (found[0], provenance)
        return self._profiles[symbol]

    def _periods(self, symbol: str, period_type: PeriodType, limit: int) -> list[FinancialPeriod]:
        params = {
            "symbol": symbol,
            "period": "annual" if period_type == PeriodType.ANNUAL else "quarter",
            "limit": str(limit),
        }
        income, income_source = self._get("income-statement", params)
        balance, balance_source = self._get("balance-sheet-statement", params)
        cash_flow, cash_source = self._get("cash-flow-statement", params)
        provenance = Provenance(
            provider=self.provider,
            endpoint="; ".join(
                source.endpoint for source in (income_source, balance_source, cash_source)
            ),
            retrieved_at=income_source.retrieved_at,
        )
        balance_by_date = {row.get("date"): row for row in rows(balance)}
        cash_by_date = {row.get("date"): row for row in rows(cash_flow)}
        periods = []
        for row in rows(income):
            end = to_date(row.get("date"))
            if end is None:
                continue
            sheet = balance_by_date.get(row.get("date"), {})
            cash = cash_by_date.get(row.get("date"), {})
            periods.append(
                FinancialPeriod(
                    period_type=period_type,
                    fiscal_year=to_int(row.get("fiscalYear", row.get("calendarYear"))),
                    fiscal_period=to_text(row.get("period")),
                    period_end=end,
                    filing_date=to_date(row.get("filingDate", row.get("fillingDate"))),
                    currency=to_text(row.get("reportedCurrency")),
                    revenue=to_decimal(row.get("revenue")),
                    gross_profit=to_decimal(row.get("grossProfit")),
                    operating_income=to_decimal(row.get("operatingIncome")),
                    net_income=to_decimal(row.get("netIncome")),
                    ebitda=to_decimal(row.get("ebitda")),
                    eps_diluted=to_decimal(row.get("epsDiluted", row.get("epsdiluted"))),
                    shares_diluted=to_decimal(row.get("weightedAverageShsOutDil")),
                    operating_cash_flow=to_decimal(cash.get("operatingCashFlow")),
                    capital_expenditure=to_decimal(cash.get("capitalExpenditure")),
                    acquisitions=to_decimal(cash.get("acquisitionsNet")),
                    total_debt=to_decimal(sheet.get("totalDebt")),
                    cash_and_equivalents=to_decimal(sheet.get("cashAndCashEquivalents")),
                    total_equity=to_decimal(sheet.get("totalStockholdersEquity")),
                    provenance=provenance,
                )
            )
        return periods

    def _get(self, path: str, params: dict[str, str]) -> tuple[Any, Provenance]:
        data, provenance = get_json(
            f"{self._base_url}/{path}",
            provider=self.provider,
            timeout_seconds=self._timeout,
            params=params,
            secret_params={"apikey": self._api_key},
            transport=self._transport,
        )
        # FMP reports some failures (bad key, plan limits) as a 200 with an error object; the
        # message is not passed on in case it echoes request details.
        if isinstance(data, dict) and "Error Message" in data:
            raise ProviderError(f"FMP {path} returned an error response")
        return data, provenance
