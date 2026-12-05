from datetime import date
from decimal import Decimal

import httpx
import pytest

from sources.discovery.common import ProviderError, get_json, to_date, to_decimal, to_int


def test_numbers_become_exact_decimals_and_junk_becomes_none() -> None:
    assert to_decimal(0.1) == Decimal("0.1")
    assert to_decimal(12) == Decimal(12)
    assert to_decimal(" 3.5 ") == Decimal("3.5")
    assert to_decimal("n/a") is None
    assert to_decimal(float("nan")) is None
    assert to_decimal("Infinity") is None
    assert to_decimal(True) is None
    assert to_decimal(None) is None


def test_dates_and_integers_are_parsed_strictly() -> None:
    assert to_date("2025-01-31 00:00:00") == date(2025, 1, 31)
    assert to_date("2025-13-01") is None
    assert to_date(20250131) is None
    assert to_int("2025") == 2025
    assert to_int("2025.5") is None


def test_secret_parameters_are_sent_but_left_out_of_the_provenance() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    data, provenance = get_json(
        "https://example.test/v1/thing",
        provider="test",
        timeout_seconds=5,
        params={"symbol": "ABC"},
        secret_params={"apikey": "hidden"},
        transport=httpx.MockTransport(handler),
    )

    assert data == {"ok": True}
    assert seen[0].url.params["apikey"] == "hidden"
    assert provenance.endpoint == "/v1/thing?symbol=ABC"


def test_invalid_json_is_a_provider_error() -> None:
    with pytest.raises(ProviderError, match="invalid JSON"):
        get_json(
            "https://example.test/v1/thing",
            provider="test",
            timeout_seconds=5,
            transport=httpx.MockTransport(lambda request: httpx.Response(200, text="<html>")),
        )
