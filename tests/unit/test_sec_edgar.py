from datetime import date
from decimal import Decimal

import httpx
import pytest

from sources.discovery.common import ProviderError
from sources.discovery.sec_edgar import SecEdgarClient

TICKERS = {"0": {"cik_str": 320193, "ticker": "ABC", "title": "ABC Corp"}}


def _fact(start: str, end: str, val: float, form: str = "10-K", filed: str = "2026-02-15"):
    return {"start": start, "end": end, "val": val, "form": form, "filed": filed}


FACTS = {
    "facts": {
        "us-gaap": {
            "Revenues": {
                "units": {
                    "USD": [
                        _fact("2024-01-01", "2024-12-31", 900, filed="2025-02-15"),
                        # A later filing restates 2024; the latest filing wins.
                        _fact("2024-01-01", "2024-12-31", 950),
                        # A quarter reported inside a 10-K is not a full year.
                        _fact("2025-10-01", "2025-12-31", 300),
                        _fact("2025-01-01", "2025-09-30", 700, form="10-Q"),
                        _fact("2025-01-01", "2025-12-31", 1100),
                    ]
                }
            },
            # Higher-priority tag: wins for 2025.
            "RevenueFromContractWithCustomerExcludingAssessedTax": {
                "units": {"USD": [_fact("2025-01-01", "2025-12-31", 1200)]}
            },
            "OperatingIncomeLoss": {"units": {"USD": [_fact("2025-01-01", "2025-12-31", -50)]}},
        }
    }
}


def _client(requests: list[httpx.Request]) -> SecEdgarClient:
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("company_tickers.json"):
            return httpx.Response(200, json=TICKERS)
        if request.url.path.endswith("CIK0000320193.json"):
            return httpx.Response(200, json=FACTS)
        return httpx.Response(404)

    return SecEdgarClient(
        "StockLens test tester@example.org",
        timeout_seconds=5,
        transport=httpx.MockTransport(handler),
    )


def test_annual_figures_come_from_the_latest_10k_filing_per_period() -> None:
    requests: list[httpx.Request] = []

    statements = _client(requests).get_financials("abc", annual_periods=5, quarterly_periods=8)

    assert [p.period_end for p in statements.annual] == [date(2024, 12, 31), date(2025, 12, 31)]
    assert [p.revenue for p in statements.annual] == [Decimal(950), Decimal(1200)]
    assert [p.operating_income for p in statements.annual] == [None, Decimal(-50)]
    assert statements.annual[1].filing_date == date(2026, 2, 15)
    assert statements.annual[0].provenance.provider == "sec"
    assert statements.quarterly == []
    assert requests[0].headers["User-Agent"] == "StockLens test tester@example.org"


def test_the_ticker_map_is_downloaded_once_per_client() -> None:
    requests: list[httpx.Request] = []
    client = _client(requests)

    client.get_financials("ABC", annual_periods=5, quarterly_periods=0)
    client.get_financials("ABC", annual_periods=5, quarterly_periods=0)

    paths = [request.url.path for request in requests]
    assert paths.count("/files/company_tickers.json") == 1


def test_an_unknown_ticker_is_a_provider_error() -> None:
    with pytest.raises(ProviderError, match="no CIK for ZZZ"):
        _client([]).get_financials("ZZZ", annual_periods=5, quarterly_periods=0)


def test_a_user_agent_is_required() -> None:
    with pytest.raises(ValueError, match="User-Agent"):
        SecEdgarClient(" ", timeout_seconds=5)
