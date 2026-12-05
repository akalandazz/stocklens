from datetime import date
from decimal import Decimal

import httpx
import pytest

from discovery.models import UniverseQuery
from sources.discovery.common import ProviderError
from sources.discovery.fmp import FmpClient

KEY = "test-key-123"


def _client(handler) -> FmpClient:
    return FmpClient(KEY, timeout_seconds=5, transport=httpx.MockTransport(handler))


def test_screener_listings_are_parsed_and_funds_skipped() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json=[
                {
                    "symbol": "abc",
                    "companyName": "ABC Corp",
                    "marketCap": 1500000000,
                    "sector": "Technology",
                    "industry": "Semiconductors",
                    "exchangeShortName": "NASDAQ",
                },
                {"symbol": "ETF1", "isEtf": True},
                {"symbol": "ABC", "companyName": "Duplicate"},
            ],
        )

    listings = _client(handler).list_companies(
        UniverseQuery(
            industries=["Semiconductors"],
            exchanges=["NYSE", "NASDAQ"],
            min_market_cap=Decimal("3e8"),
            limit=10,
        )
    )

    assert [listing.symbol for listing in listings] == ["ABC"]
    assert listings[0].market_cap == Decimal(1500000000)
    assert listings[0].exchange == "NASDAQ"
    params = requests[0].url.params
    assert requests[0].url.path == "/stable/company-screener"
    assert params["industry"] == "Semiconductors"
    assert params["exchange"] == "NYSE,NASDAQ"
    assert params["marketCapMoreThan"] == "300000000"
    assert params["apikey"] == KEY
    assert KEY not in listings[0].provenance.endpoint


def test_a_theme_without_industries_queries_each_sector() -> None:
    sectors: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sectors.append(request.url.params["sector"])
        return httpx.Response(200, json=[])

    _client(handler).list_companies(
        UniverseQuery(
            sectors=["Technology", "Utilities"],
            exchanges=["NYSE"],
            min_market_cap=Decimal(0),
            limit=5,
        )
    )

    assert sectors == ["Technology", "Utilities"]


def test_profile_and_market_data_share_one_request() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(
            200,
            json=[
                {
                    "symbol": "ABC",
                    "companyName": "ABC Corp",
                    "exchange": "NASDAQ",
                    "price": 12.5,
                    "marketCap": 1000000000,
                    "averageVolume": 200000,
                    "description": "Industrial robots.",
                    "cik": "0000123456",
                }
            ],
        )

    client = _client(handler)
    profile = client.get_profile("ABC")
    market = client.get_market_data("ABC")

    assert calls == ["/stable/profile"]
    assert profile.description == "Industrial robots."
    assert profile.cik == "0000123456"
    assert market.price == Decimal("12.5")
    assert market.average_dollar_volume == Decimal(2500000)


def test_an_empty_profile_is_a_provider_error() -> None:
    client = _client(lambda request: httpx.Response(200, json=[]))

    with pytest.raises(ProviderError, match="no profile for ABC"):
        client.get_profile("ABC")


def _statement_handler(request: httpx.Request) -> httpx.Response:
    if request.url.params["period"] == "quarter":
        return httpx.Response(402, json={"message": "premium"})
    path = request.url.path
    if path.endswith("income-statement"):
        rows = [
            {
                "date": "2025-12-31",
                "fiscalYear": "2025",
                "period": "FY",
                "filingDate": "2026-02-20",
                "reportedCurrency": "USD",
                "revenue": 1000,
                "grossProfit": 600.5,
                "operatingIncome": None,
                "epsDiluted": 1.25,
                "weightedAverageShsOutDil": 100,
            }
        ]
    elif path.endswith("balance-sheet-statement"):
        rows = [
            {
                "date": "2025-12-31",
                "totalDebt": 50,
                "cashAndCashEquivalents": 20,
                "totalStockholdersEquity": 500,
            }
        ]
    else:
        rows = [
            {
                "date": "2025-12-31",
                "operatingCashFlow": 200,
                "capitalExpenditure": -30,
                "acquisitionsNet": 0,
            }
        ]
    return httpx.Response(200, json=rows)


def test_statements_are_merged_by_period_and_missing_values_stay_missing() -> None:
    statements = _client(_statement_handler).get_financials(
        "ABC", annual_periods=5, quarterly_periods=8
    )

    period = statements.annual[0]
    assert period.period_end == date(2025, 12, 31)
    assert period.filing_date == date(2026, 2, 20)
    assert period.fiscal_year == 2025
    assert period.revenue == Decimal(1000)
    assert period.gross_profit == Decimal("600.5")
    assert period.operating_income is None
    assert period.total_debt == Decimal(50)
    assert period.capital_expenditure == Decimal(-30)
    assert "income-statement" in period.provenance.endpoint
    assert KEY not in period.provenance.endpoint


def test_quarterly_statements_outside_the_plan_are_an_issue_not_a_failure() -> None:
    statements = _client(_statement_handler).get_financials(
        "ABC", annual_periods=5, quarterly_periods=8
    )

    assert statements.quarterly == []
    assert statements.issues == [
        "Quarterly statements unavailable: fmp request to /stable/income-statement "
        "returned HTTP 402"
    ]


def test_http_errors_never_carry_the_api_key() -> None:
    client = _client(lambda request: httpx.Response(401, text=f"bad key {KEY}"))

    with pytest.raises(ProviderError) as error:
        client.get_profile("ABC")

    assert KEY not in str(error.value)
    assert "HTTP 401" in str(error.value)


def test_connection_errors_never_carry_the_api_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}", request=request)

    with pytest.raises(ProviderError) as error:
        _client(handler).get_profile("ABC")

    assert KEY not in str(error.value)
    assert error.value.__suppress_context__


def test_error_payloads_are_provider_errors_without_their_message() -> None:
    client = _client(
        lambda request: httpx.Response(200, json={"Error Message": f"Invalid key {KEY}"})
    )

    with pytest.raises(ProviderError) as error:
        client.get_profile("ABC")

    assert KEY not in str(error.value)


def test_an_empty_api_key_is_rejected() -> None:
    with pytest.raises(ValueError, match="empty"):
        FmpClient(" ", timeout_seconds=5)
