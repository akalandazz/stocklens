"""Helpers shared by the data collectors."""

import hashlib
from urllib.parse import urlsplit


def is_http_url(url: str) -> bool:
    """Only http(s) links may become sources; feeds can carry javascript:/data: URLs."""
    parts = urlsplit(url)
    return parts.scheme.lower() in {"http", "https"} and bool(parts.netloc)


def source_id(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]
