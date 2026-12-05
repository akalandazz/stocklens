import pytest

from notifiers.telegram import TelegramNotifier


@pytest.mark.parametrize(("bot_token", "chat_id"), [("", "chat"), ("token", " ")])
def test_notifier_needs_a_bot_token_and_a_chat_id(bot_token: str, chat_id: str) -> None:
    with pytest.raises(ValueError, match="bot token and a chat ID"):
        TelegramNotifier(bot_token, chat_id, timeout_seconds=5)
