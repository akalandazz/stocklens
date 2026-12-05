from decimal import Decimal

import httpx

from discovery.interfaces import DiscoveryNotifier
from discovery.models import DiscoveryDigest
from research.interfaces import Notifier
from research.models import CompanyResult, PortfolioReport

# Telegram rejects messages longer than this many characters.
MAX_MESSAGE_LENGTH = 4096


class TelegramNotifier(Notifier, DiscoveryNotifier):
    def __init__(
        self,
        bot_token: str,
        chat_id: str,
        *,
        timeout_seconds: float,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not bot_token.strip() or not chat_id.strip():
            raise ValueError("TelegramNotifier needs a bot token and a chat ID")
        self._bot_token = bot_token
        self._chat_id = chat_id
        self._timeout = timeout_seconds
        self._transport = transport

    def send(self, report: PortfolioReport, html_path: str) -> None:
        self._send_text(format_research(report))

    def send_digest(self, digest: DiscoveryDigest) -> None:
        self._send_text(format_digest(digest))

    def _send_text(self, text: str) -> None:
        # Plain text (no parse_mode): provider-supplied company names cannot inject markup.
        endpoint = f"https://api.telegram.org/bot{self._bot_token}/sendMessage"
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                response = client.post(
                    endpoint,
                    json={
                        "chat_id": self._chat_id,
                        "text": text,
                        "disable_web_page_preview": True,
                    },
                )
                response.raise_for_status()
                body = response.json()
        except httpx.HTTPError as exc:
            # Re-raised without the original: httpx errors include the URL, which holds the token.
            raise RuntimeError(f"Telegram notification failed ({type(exc).__name__})") from None
        if not body.get("ok"):
            raise RuntimeError(f"Telegram rejected the notification: {body}")


def format_research(report: PortfolioReport) -> str:
    """Each ticker's collected financial data as plain text, cut to Telegram's message limit.

    Only snapshot values from the data collectors appear, formatted as in the HTML report; no
    LLM text, so the message carries no unvalidated claims."""
    blocks = [f"StockLens financial data ({report.generated_at:%Y-%m-%d})"]
    blocks.extend(_company_financials(result) for result in report.companies)
    return _fit("\n\n".join(blocks))


def _company_financials(result: CompanyResult) -> str:
    snapshot = result.snapshot
    if snapshot is None:
        return f"{result.ticker}: financial data unavailable"
    currency = f" {snapshot.currency}" if snapshot.currency else ""
    as_of = f"{snapshot.as_of:%Y-%m-%d}" if snapshot.as_of else "unavailable"
    market_as_of = (
        f"{snapshot.market_data_as_of:%Y-%m-%d}" if snapshot.market_data_as_of else "unavailable"
    )
    stale = " (STALE)" if snapshot.stale else ""
    market_stale = " (STALE)" if snapshot.market_data_stale else ""
    return "\n".join(
        [
            f"{snapshot.ticker} {snapshot.company_name}",
            f"Financial data as of {as_of}{stale}; market data as of {market_as_of}{market_stale}",
            f"Share price: {_amount(snapshot.price, currency)}",
            f"Market cap: {_amount(snapshot.market_cap, currency)}",
            f"Revenue: {_amount(snapshot.revenue, currency)}",
            f"Revenue growth: {_ratio_percent(snapshot.revenue_growth)}",
            f"Gross margin: {_ratio_percent(snapshot.gross_margin)}",
            f"Operating margin: {_ratio_percent(snapshot.operating_margin)}",
            f"Free cash flow: {_amount(snapshot.free_cash_flow, currency)}",
            f"Total debt: {_amount(snapshot.total_debt, currency)}",
            f"Cash: {_amount(snapshot.cash, currency)}",
            f"P/E: {_amount(snapshot.pe_ratio)}",
            f"EV/Sales: {_amount(snapshot.ev_to_sales)}",
        ]
    )


def _amount(value: float | None, suffix: str = "") -> str:
    return "n/a" if value is None else f"{value:,.2f}{suffix}"


def _ratio_percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:,.2f}%"


def _fit(text: str) -> str:
    if len(text) > MAX_MESSAGE_LENGTH:
        text = text[: MAX_MESSAGE_LENGTH - 1] + "…"
    return text


def format_digest(digest: DiscoveryDigest) -> str:
    """The discovery digest as plain text, cut to Telegram's message limit."""
    statuses = ", ".join(f"{status}: {count}" for status, count in digest.by_status.items())
    lines = [
        f"StockLens growth discovery ({digest.started_at:%Y-%m-%d})",
        f"Run {digest.run_id} (scoring {digest.scoring_version})",
        f"Discovered: {digest.discovered}" + (f" ({statuses})" if statuses else ""),
        "",
    ]
    if digest.top_ranked:
        lines.append(
            f"Top {len(digest.top_ranked)} of {digest.ranked_total} ranked "
            "(screening order for further research, not a recommendation):"
        )
        for entry in digest.top_ranked:
            label = f"{entry.symbol} {entry.name}" if entry.name else entry.symbol
            theme = f" [{entry.theme}]" if entry.theme else ""
            lines.append(
                f"{entry.rank}. {label}{theme}, score {_number(entry.growth_score)}, "
                f"coverage {_percent(entry.coverage)}"
            )
    else:
        lines.append("No candidate was ranked.")
    if digest.failed_symbols:
        lines.append(f"Failed: {', '.join(digest.failed_symbols)}")
    if digest.issue_count:
        lines.append(f"Issues: {digest.issue_count} (see the run log)")
    return _fit("\n".join(lines))


def _number(value: Decimal | None) -> str:
    return "n/a" if value is None else f"{value:.1f}"


def _percent(value: Decimal | None) -> str:
    return "n/a" if value is None else f"{value * 100:.0f}%"
