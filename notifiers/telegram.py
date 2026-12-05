from decimal import Decimal

import httpx

from discovery.interfaces import DiscoveryNotifier
from discovery.models import DiscoveryDigest
from research.interfaces import Notifier
from research.models import PortfolioReport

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
        succeeded = [result.ticker for result in report.companies if result.completed]
        failed = [result.ticker for result in report.companies if not result.completed]
        message = (
            f"StockLens daily research ({report.generated_at:%Y-%m-%d})\n"
            f"Completed: {', '.join(succeeded) or 'none'}\n"
            f"Unavailable: {', '.join(failed) or 'none'}\n"
            f"HTML report: {html_path}"
        )
        self._send_text(message)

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
    text = "\n".join(lines)
    if len(text) > MAX_MESSAGE_LENGTH:
        text = text[: MAX_MESSAGE_LENGTH - 1] + "…"
    return text


def _number(value: Decimal | None) -> str:
    return "n/a" if value is None else f"{value:.1f}"


def _percent(value: Decimal | None) -> str:
    return "n/a" if value is None else f"{value * 100:.0f}%"
