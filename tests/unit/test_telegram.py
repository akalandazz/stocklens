import json
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest

from discovery.models import DigestEntry, DiscoveryDigest
from notifiers.telegram import MAX_MESSAGE_LENGTH, TelegramNotifier, format_digest, format_research
from research.models import (
    CompanyResult,
    CompanySnapshot,
    CompanyStatus,
    PortfolioReport,
    SourcedClaim,
)

TOKEN = "123456:SECRET-bot-token"


def _snapshot(ticker: str = "ABB", **values) -> CompanySnapshot:
    defaults = {
        "ticker": ticker,
        "company_name": "ABB Ltd",
        "currency": "USD",
        "as_of": datetime(2026, 9, 30, tzinfo=UTC),
        "market_data_as_of": datetime(2026, 12, 5, tzinfo=UTC),
        "price": 52.5,
        "market_cap": 97_000_000_000.0,
        "revenue": 32_850_000_000.0,
        "revenue_growth": 0.0425,
        "gross_margin": 0.375,
        "operating_margin": 0.162,
        "free_cash_flow": 3_900_000_000.0,
        "total_debt": 8_100_000_000.0,
        "cash": 4_200_000_000.0,
        "pe_ratio": 27.3,
        "ev_to_sales": None,
    }
    return CompanySnapshot(**(defaults | values))


def _report(*companies: CompanyResult) -> PortfolioReport:
    return PortfolioReport(
        run_id=uuid4(),
        generated_at=datetime(2026, 12, 6, tzinfo=UTC),
        investment_horizon="1-3",
        companies=list(companies),
        comparative_assessment=[SourcedClaim(text="LLM comparison text", source_ids=["s1"])],
        caveats=["LLM caveat text"],
    )


def _digest(**values) -> DiscoveryDigest:
    defaults = {
        "run_id": uuid4(),
        "started_at": datetime(2026, 12, 6, tzinfo=UTC),
        "scoring_version": "growth-v1",
        "discovered": 3,
        "by_status": {"failed": 1, "scored": 2},
        "top_ranked": [
            DigestEntry(
                rank=1,
                symbol="NVDA",
                name="NVIDIA Corporation",
                theme="ai_semiconductors",
                growth_score=Decimal("78.43"),
                coverage=Decimal("0.95"),
            ),
            DigestEntry(rank=2, symbol="AMD"),
        ],
        "ranked_total": 2,
        "failed_symbols": ["INTC"],
        "issue_count": 1,
    }
    return DiscoveryDigest(**(defaults | values))


def _notifier(handler) -> TelegramNotifier:
    return TelegramNotifier(
        TOKEN, "chat-1", timeout_seconds=5, transport=httpx.MockTransport(handler)
    )


@pytest.mark.parametrize(("bot_token", "chat_id"), [("", "chat"), ("token", " ")])
def test_notifier_needs_a_bot_token_and_a_chat_id(bot_token: str, chat_id: str) -> None:
    with pytest.raises(ValueError, match="bot token and a chat ID"):
        TelegramNotifier(bot_token, chat_id, timeout_seconds=5)


def test_digest_is_sent_as_plain_text_to_the_chat() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    _notifier(handler).send_digest(_digest())

    [request] = requests
    payload = json.loads(request.content)
    assert payload["chat_id"] == "chat-1"
    assert "parse_mode" not in payload
    text = payload["text"]
    assert "1. NVDA NVIDIA Corporation [ai_semiconductors], score 78.4, coverage 95%" in text
    assert "2. AMD, score n/a, coverage n/a" in text
    assert "not a recommendation" in text
    assert "Failed: INTC" in text
    assert "Issues: 1" in text


def test_digest_without_ranked_candidates_says_so() -> None:
    text = format_digest(_digest(top_ranked=[], ranked_total=0))

    assert "No candidate was ranked." in text


def test_a_long_digest_is_cut_to_the_telegram_limit() -> None:
    entries = [DigestEntry(rank=i, symbol=f"S{i}", name="N" * 200, theme="t") for i in range(1, 51)]

    text = format_digest(_digest(top_ranked=entries, ranked_total=50))

    assert len(text) == MAX_MESSAGE_LENGTH
    assert text.endswith("…")


def test_a_failed_request_never_reveals_the_bot_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"ok": False})

    with pytest.raises(RuntimeError) as error:
        _notifier(handler).send_digest(_digest())

    assert TOKEN not in str(error.value)
    assert error.value.__cause__ is None
    assert error.value.__suppress_context__


def test_a_rejected_message_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": False, "description": "chat not found"})

    with pytest.raises(RuntimeError, match="rejected"):
        _notifier(handler).send_digest(_digest())


def test_research_message_lists_each_tickers_financial_data() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    report = _report(
        CompanyResult(ticker="ABB", snapshot=_snapshot(), status=CompanyStatus.COMPLETED)
    )
    _notifier(handler).send(report, "reports/research-run.html")

    [request] = requests
    text = json.loads(request.content)["text"]
    assert text == (
        "StockLens financial data (2026-12-06)\n"
        "\n"
        "ABB ABB Ltd\n"
        "Financial data as of 2026-09-30; market data as of 2026-12-05\n"
        "Share price: 52.50 USD\n"
        "Market cap: 97,000,000,000.00 USD\n"
        "Revenue: 32,850,000,000.00 USD\n"
        "Revenue growth: 4.25%\n"
        "Gross margin: 37.50%\n"
        "Operating margin: 16.20%\n"
        "Free cash flow: 3,900,000,000.00 USD\n"
        "Total debt: 8,100,000,000.00 USD\n"
        "Cash: 4,200,000,000.00 USD\n"
        "P/E: 27.30\n"
        "EV/Sales: n/a"
    )


def test_research_message_leaves_out_llm_text_and_the_report_path() -> None:
    text = format_research(
        _report(CompanyResult(ticker="ABB", snapshot=_snapshot(), status=CompanyStatus.COMPLETED))
    )

    assert "LLM" not in text
    assert "reports/" not in text
    assert "Completed" not in text


def test_research_message_shows_a_failed_tickers_collected_data_and_staleness() -> None:
    text = format_research(
        _report(
            CompanyResult(
                ticker="ABB",
                snapshot=_snapshot(stale=True, market_data_stale=True, market_data_as_of=None),
                error="LLMResponseError: refused",
                status=CompanyStatus.FAILED,
            ),
            CompanyResult(ticker="XYZ", error="no snapshot", status=CompanyStatus.FAILED),
        )
    )

    assert "Financial data as of 2026-09-30 (STALE); market data as of unavailable (STALE)" in text
    assert "Share price: 52.50 USD" in text
    assert "XYZ: financial data unavailable" in text
    assert "refused" not in text


def test_a_long_research_message_is_cut_to_the_telegram_limit() -> None:
    companies = [
        CompanyResult(ticker=f"T{i}", snapshot=_snapshot(f"T{i}"), status=CompanyStatus.COMPLETED)
        for i in range(40)
    ]

    text = format_research(_report(*companies))

    assert len(text) == MAX_MESSAGE_LENGTH
    assert text.endswith("…")
