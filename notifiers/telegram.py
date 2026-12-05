import httpx

from research.interfaces import Notifier
from research.models import PortfolioReport


class TelegramNotifier(Notifier):
    def __init__(self, bot_token: str, chat_id: str, *, timeout_seconds: float) -> None:
        if not bot_token.strip() or not chat_id.strip():
            raise ValueError("TelegramNotifier needs a bot token and a chat ID")
        self._bot_token = bot_token
        self._chat_id = chat_id
        self._timeout = timeout_seconds

    def send(self, report: PortfolioReport, html_path: str) -> None:
        succeeded = [result.ticker for result in report.companies if result.completed]
        failed = [result.ticker for result in report.companies if not result.completed]
        message = (
            f"StockLens daily research ({report.generated_at:%Y-%m-%d})\n"
            f"Completed: {', '.join(succeeded) or 'none'}\n"
            f"Unavailable: {', '.join(failed) or 'none'}\n"
            f"HTML report: {html_path}"
        )
        endpoint = f"https://api.telegram.org/bot{self._bot_token}/sendMessage"
        try:
            with httpx.Client(timeout=self._timeout) as client:
                response = client.post(
                    endpoint,
                    json={
                        "chat_id": self._chat_id,
                        "text": message,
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
