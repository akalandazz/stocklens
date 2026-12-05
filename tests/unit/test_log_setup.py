import logging

from log_setup import configure_logging


def test_http_client_request_logs_are_suppressed_to_protect_bot_token() -> None:
    # httpx logs full request URLs at INFO; Telegram URLs contain the bot token.
    configure_logging("DEBUG")
    assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)
    assert not logging.getLogger("httpcore").isEnabledFor(logging.INFO)
