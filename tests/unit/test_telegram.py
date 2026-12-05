import json
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest

from discovery.models import DigestEntry, DiscoveryDigest
from notifiers.telegram import MAX_MESSAGE_LENGTH, TelegramNotifier, format_digest

TOKEN = "123456:SECRET-bot-token"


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
