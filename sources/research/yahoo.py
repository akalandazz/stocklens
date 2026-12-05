from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import yfinance as yf

from research.interfaces import DataCollector
from research.models import CollectedData, CompanySnapshot, SourceReference
from sources.research.common import source_id

logger = logging.getLogger(__name__)


def _number(value: Any) -> float | None:
    try:
        if value is None:
            return None
        result = float(value)
        return result if result == result and abs(result) != float("inf") else None
    except (TypeError, ValueError):
        return None


def _statement_value(frame: Any, *labels: str) -> float | None:
    if frame is None or getattr(frame, "empty", True):
        return None
    wanted = {label.casefold() for label in labels}
    for index, value in frame.iterrows():
        if str(index).casefold() in wanted:
            return _number(value.iloc[0] if hasattr(value, "iloc") else value)
    return None


class YahooFinanceCollector(DataCollector):
    """Financial statements, ratios and the latest quote. The only collector that supplies the
    company snapshot; a failure here leaves the company without data."""

    def collect(self, ticker: str) -> CollectedData:
        instrument = yf.Ticker(ticker)
        info = instrument.info or {}
        financials = instrument.financials
        balance = instrument.balance_sheet
        cashflow = instrument.cashflow
        history = instrument.history(period="5d")
        closes = history["Close"].dropna() if "Close" in history else []
        latest_price = _number(closes.iloc[-1]) if len(closes) else None
        market_data_as_of = None
        if latest_price is not None:
            latest_market_date = history.index[-1]
            if hasattr(latest_market_date, "to_pydatetime"):
                latest_market_date = latest_market_date.to_pydatetime()
            if latest_market_date.tzinfo is None:
                market_data_as_of = latest_market_date.replace(tzinfo=UTC)
            else:
                market_data_as_of = latest_market_date.astimezone(UTC)
        revenue = _statement_value(financials, "Total Revenue", "Operating Revenue")
        prior_revenue = None
        if financials is not None and not financials.empty:
            revenue_row = next(
                (
                    row
                    for row in financials.index
                    if str(row).casefold() in {"total revenue", "operating revenue"}
                ),
                None,
            )
            if revenue_row is not None and len(financials.loc[revenue_row]) > 1:
                prior_revenue = _number(financials.loc[revenue_row].iloc[1])
        gross_profit = _statement_value(financials, "Gross Profit")
        operating_income = _statement_value(financials, "Operating Income")
        operating_cash_flow = _statement_value(
            cashflow, "Operating Cash Flow", "Total Cash From Operating Activities"
        )
        capital_expenditure = _statement_value(
            cashflow, "Capital Expenditure", "Capital Expenditures"
        )
        free_cash_flow = _statement_value(cashflow, "Free Cash Flow")
        if (
            free_cash_flow is None
            and operating_cash_flow is not None
            and capital_expenditure is not None
        ):
            free_cash_flow = operating_cash_flow - abs(capital_expenditure)
        debt = _statement_value(balance, "Total Debt")
        if debt is None:
            long_term_debt = _statement_value(
                balance, "Long Term Debt", "Long Term Debt And Capital Lease Obligation"
            )
            current_debt = _statement_value(
                balance, "Current Debt", "Current Debt And Capital Lease Obligation"
            )
            # Both parts are required: treating a missing current portion as zero
            # would understate total debt without any caveat.
            debt = (
                long_term_debt + current_debt
                if long_term_debt is not None and current_debt is not None
                else None
            )
        cash = _statement_value(
            balance, "Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"
        )
        market_cap = _number(info.get("marketCap"))
        ev = _number(info.get("enterpriseValue"))
        revenue_growth = (
            (revenue / prior_revenue) - 1
            if revenue is not None and prior_revenue not in (None, 0)
            else None
        )
        # Oldest of the latest statement periods. None when no statement date can be
        # read, so the snapshot is treated as stale instead of as current.
        latest_date: datetime | None = None
        for frame in (financials, balance, cashflow):
            if frame is not None and not frame.empty:
                try:
                    date = frame.columns[0].to_pydatetime()
                    if date.tzinfo is None:
                        date = date.replace(tzinfo=UTC)
                    latest_date = date if latest_date is None else min(latest_date, date)
                except (AttributeError, TypeError):
                    logger.warning(
                        "Could not read financial statement period date",
                        extra={"ticker": ticker},
                    )
        url = f"https://finance.yahoo.com/quote/{quote(ticker)}/"
        source = SourceReference(
            id=source_id(url),
            url=url,
            title=f"Yahoo Finance data for {ticker}",
            source_type="financial_data",
        )
        fields = {
            "revenue": revenue,
            "prior_revenue": prior_revenue,
            "revenue_growth": revenue_growth,
            "gross_margin": gross_profit / revenue
            if gross_profit is not None and revenue
            else None,
            "operating_margin": operating_income / revenue
            if operating_income is not None and revenue
            else None,
            "free_cash_flow": free_cash_flow,
            "total_debt": debt,
            "cash": cash,
            "market_cap": market_cap,
            "pe_ratio": _number(info.get("trailingPE")),
            "ev_to_sales": ev / revenue if ev is not None and revenue else None,
            "price": latest_price,
        }
        missing = [field for field, value in fields.items() if value is None]
        snapshot = CompanySnapshot(
            ticker=ticker,
            company_name=str(info.get("longName") or info.get("shortName") or ticker),
            currency=info.get("currency"),
            as_of=latest_date,
            market_data_as_of=market_data_as_of,
            sources=[source],
            missing_fields=missing,
            **fields,
        )
        return CollectedData(snapshot=snapshot)
