from datetime import UTC, datetime
from email.utils import format_datetime

import httpx
import pandas as pd
import pytest

from sources.research.common import is_http_url
from sources.research.rss import RssNewsCollector, _mentions_ticker
from sources.research.sec import SecFilingsCollector
from sources.research.yahoo import YahooFinanceCollector


def test_financial_metrics_are_calculated_from_provider_statements(monkeypatch) -> None:
    columns = pd.to_datetime(["2025-12-31", "2024-12-31"])
    statements = pd.DataFrame(
        [
            [200.0, 100.0],
            [80.0, 35.0],
            [30.0, 10.0],
        ],
        index=["Total Revenue", "Gross Profit", "Operating Income"],
        columns=columns,
    )
    balance_sheet = pd.DataFrame(
        [[40.0], [8.0]],
        index=["Total Debt", "Cash And Cash Equivalents"],
        columns=columns[:1],
    )
    cashflow = pd.DataFrame(
        [[25.0], [-5.0]],
        index=["Operating Cash Flow", "Capital Expenditure"],
        columns=columns[:1],
    )
    history = pd.DataFrame(
        {"Close": [14.0, 15.0]},
        index=pd.to_datetime(["2026-01-01", "2026-01-02"]),
    )

    class FakeTicker:
        def __init__(self) -> None:
            self.info = {
                "longName": "Test Robotics",
                "currency": "USD",
                "marketCap": 300.0,
                "enterpriseValue": 400.0,
                "trailingPE": 20.0,
            }
            self.financials = statements
            self.balance_sheet = balance_sheet
            self.cashflow = cashflow

        @staticmethod
        def history(period: str):
            return history

    monkeypatch.setattr(
        "sources.research.yahoo.yf.Ticker",
        lambda ticker: FakeTicker(),
    )
    snapshot = YahooFinanceCollector().collect("TEST").snapshot

    assert snapshot.revenue == 200.0
    assert snapshot.revenue_growth == 1.0
    assert snapshot.gross_margin == 0.4
    assert snapshot.operating_margin == 0.15
    assert snapshot.free_cash_flow == 20.0
    assert snapshot.total_debt == 40.0
    assert snapshot.cash == 8.0
    assert snapshot.ev_to_sales == 2.0
    assert snapshot.price == 15.0
    assert snapshot.market_data_as_of is not None


@pytest.mark.parametrize(
    ("ticker", "text", "expected"),
    [
        ("SYM", "Symbotic (NASDAQ: SYM) expands warehouse automation", True),
        ("SYM", "$SYM rallies after earnings", True),
        ("SYM", "New operating system for humanoid robots", False),
        ("SYM", "Robotics symposium announced", False),
        ("ROK", "Rockwell (ROK) raises guidance", True),
        ("ROK", "Retail brokers pile into robotics ETFs", False),
    ],
)
def test_news_ticker_match_requires_whole_token(ticker: str, text: str, expected: bool) -> None:
    assert _mentions_ticker(ticker, text) is expected


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://example.com/news", True),
        ("http://example.com/news", True),
        ("javascript:alert(1)", False),
        ("data:text/html,<script>alert(1)</script>", False),
        ("//example.com/news", False),
        ("", False),
    ],
)
def test_only_http_links_are_accepted_as_sources(url: str, expected: bool) -> None:
    assert is_http_url(url) is expected


def _patch_ticker(monkeypatch, *, financials, balance_sheet, cashflow) -> None:
    class FakeTicker:
        info = {"longName": "Test Robotics", "currency": "USD"}

        def __init__(self) -> None:
            self.financials = financials
            self.balance_sheet = balance_sheet
            self.cashflow = cashflow

        @staticmethod
        def history(period: str):
            return pd.DataFrame()

    monkeypatch.setattr(
        "sources.research.yahoo.yf.Ticker",
        lambda ticker: FakeTicker(),
    )


def test_missing_current_debt_leaves_total_debt_unavailable(monkeypatch) -> None:
    columns = pd.to_datetime(["2025-12-31"])
    balance_sheet = pd.DataFrame([[40.0]], index=["Long Term Debt"], columns=columns)
    _patch_ticker(
        monkeypatch,
        financials=pd.DataFrame(),
        balance_sheet=balance_sheet,
        cashflow=pd.DataFrame(),
    )

    snapshot = YahooFinanceCollector().collect("TEST").snapshot

    assert snapshot.total_debt is None
    assert "total_debt" in snapshot.missing_fields


def test_snapshot_without_statement_dates_has_no_as_of(monkeypatch) -> None:
    _patch_ticker(
        monkeypatch,
        financials=pd.DataFrame(),
        balance_sheet=pd.DataFrame(),
        cashflow=pd.DataFrame(),
    )

    snapshot = YahooFinanceCollector().collect("TEST").snapshot

    assert snapshot.as_of is None


def _rss_feed() -> str:
    published = format_datetime(datetime.now(UTC))
    return f"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>Robotics news</title>
<item><title>Symbotic (SYM) wins a warehouse order</title><link>https://news.example/a</link>
<description>Order details.</description><pubDate>{published}</pubDate></item>
<item><title>Robotics symposium announced</title><link>https://news.example/b</link>
<description>Not about the ticker.</description><pubDate>{published}</pubDate></item>
<item><title>SYM link that is not http</title><link>javascript:alert(1)</link>
<description>Unsafe.</description><pubDate>{published}</pubDate></item>
</channel></rss>"""


def _rss(handler, feeds=("https://feeds.example/rss",)) -> RssNewsCollector:
    return RssNewsCollector(
        feeds=list(feeds),
        timeout_seconds=5,
        news_max_age_days=30,
        transport=httpx.MockTransport(handler),
    )


def test_rss_collector_keeps_recent_http_items_that_mention_the_ticker() -> None:
    data = _rss(lambda request: httpx.Response(200, text=_rss_feed())).collect("SYM")

    assert [item.url for item in data.news] == ["https://news.example/a"]
    assert data.snapshot is None
    assert data.issues == []


def test_rss_collector_reports_an_unreachable_feed_as_an_issue() -> None:
    data = _rss(lambda request: httpx.Response(503)).collect("SYM")

    assert data.news == []
    assert any("feeds.example" in issue for issue in data.issues)


def test_rss_collector_without_feeds_reports_missing_coverage() -> None:
    data = _rss(lambda request: httpx.Response(500), feeds=()).collect("SYM")

    assert any("No RSS feeds configured" in issue for issue in data.issues)


SEC_FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Filings</title>
<entry><title>10-K annual report</title>
<link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/report.htm"/>
<updated>2026-11-01T00:00:00-04:00</updated></entry>
</feed>"""


def test_sec_collector_returns_filings_and_sends_user_agent() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, text=SEC_FEED)

    collector = SecFilingsCollector(
        user_agent="Test contact@example.com",
        timeout_seconds=5,
        transport=httpx.MockTransport(handler),
    )
    data = collector.collect("SYM")

    assert [filing.url for filing in data.filings] == ["https://www.sec.gov/Archives/report.htm"]
    assert data.filings[0].source_type == "sec_filing"
    assert requests[0].headers["User-Agent"] == "Test contact@example.com"


def test_sec_collector_reports_a_failed_request_as_an_issue() -> None:
    collector = SecFilingsCollector(
        user_agent="Test contact@example.com",
        timeout_seconds=5,
        transport=httpx.MockTransport(lambda request: httpx.Response(503)),
    )

    data = collector.collect("SYM")

    assert data.filings == []
    assert data.issues == ["SEC filings could not be collected for SYM."]


def test_sec_collector_needs_a_user_agent() -> None:
    with pytest.raises(ValueError, match="User-Agent"):
        SecFilingsCollector(" ", timeout_seconds=5)
