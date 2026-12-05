"""Helpers shared by the discovery data providers.

``get_json`` makes exactly one GET: no retries, sleeps or caching (AGENTS.md rule 8). A failed
request raises ``ProviderError`` and the calling step records it for that symbol; the next
scheduled run tries again.
"""

from __future__ import annotations

import math
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx

from discovery.models import Provenance


class ProviderError(RuntimeError):
    """A provider request failed or returned something unusable."""


def get_json(
    url: str,
    *,
    provider: str,
    timeout_seconds: float,
    params: dict[str, Any] | None = None,
    secret_params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> tuple[Any, Provenance]:
    """GET ``url`` and return the decoded JSON with its provenance.

    ``secret_params`` (API keys) are sent but never appear in the provenance or in an error.
    httpx exception text contains the full request URL, so its errors are re-raised without
    chaining (``from None``): a chained traceback would log the key.
    """
    public = dict(params or {})
    path = urlsplit(url).path
    endpoint = f"{path}?{urlencode(public)}" if public else path
    try:
        with httpx.Client(timeout=timeout_seconds, headers=headers, transport=transport) as client:
            response = client.get(url, params={**public, **(secret_params or {})})
    except httpx.HTTPError as exc:
        raise ProviderError(f"{provider} request to {path} failed: {type(exc).__name__}") from None
    if response.status_code >= 400:
        raise ProviderError(f"{provider} request to {path} returned HTTP {response.status_code}")
    try:
        data = response.json()
    except ValueError:
        raise ProviderError(f"{provider} request to {path} returned invalid JSON") from None
    return data, Provenance(provider=provider, endpoint=endpoint)


def to_decimal(value: Any) -> Decimal | None:
    """A provider number as Decimal; None for missing, non-numeric or non-finite values.
    Floats go through ``str`` so 0.1 becomes Decimal('0.1'), not its binary expansion."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, float):
        return Decimal(str(value)) if math.isfinite(value) else None
    if isinstance(value, int | Decimal):
        number = Decimal(value)
    elif isinstance(value, str) and value.strip():
        try:
            number = Decimal(value.strip())
        except InvalidOperation:
            return None
    else:
        return None
    return number if number.is_finite() else None


def to_date(value: Any) -> date | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def to_int(value: Any) -> int | None:
    number = to_decimal(value)
    if number is None or number != number.to_integral_value():
        return None
    return int(number)


def to_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return value.strip() or None


def rows(data: Any) -> list[dict[str, Any]]:
    """The dict rows of a JSON list response; anything else is no rows."""
    if not isinstance(data, list):
        return []
    return [row for row in data if isinstance(row, dict)]
