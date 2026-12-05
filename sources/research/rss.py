from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import feedparser
import httpx

from research.interfaces import DataCollector
from research.models import CollectedData, NewsItem
from sources.research.common import is_http_url, source_id

logger = logging.getLogger(__name__)


def _mentions_ticker(ticker: str, text: str) -> bool:
    """Whole-token match, so a ticker like SYM does not match "system"."""
    pattern = rf"(?<![A-Za-z0-9]){re.escape(ticker)}(?![A-Za-z0-9])"
    return re.search(pattern, text, flags=re.IGNORECASE) is not None


class RssNewsCollector(DataCollector):
    """Recent news items from the configured RSS/Atom feeds that mention the ticker."""

    def __init__(
        self,
        feeds: list[str],
        *,
        timeout_seconds: float,
        news_max_age_days: int,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._rss_feeds = feeds
        self._timeout = timeout_seconds
        self._news_max_age = timedelta(days=news_max_age_days)
        self._transport = transport

    def _get(self, url: str) -> str:
        with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
            response = client.get(url)
            response.raise_for_status()
            return response.text

    def collect(self, ticker: str) -> CollectedData:
        items: list[NewsItem] = []
        issues: list[str] = []
        if not self._rss_feeds:
            issues.append("No RSS feeds configured; news coverage is unavailable.")
        for feed_url in self._rss_feeds:
            try:
                content = self._get(feed_url)
            except httpx.HTTPError as exc:
                logger.warning(
                    "RSS news collection failed",
                    extra={
                        "feed_host": urlsplit(feed_url).hostname,
                        "error_type": type(exc).__name__,
                    },
                )
                issues.append(
                    "Could not retrieve configured news feed at "
                    f"{urlsplit(feed_url).hostname or 'unknown host'}."
                )
                continue
            parsed = feedparser.parse(content)
            if parsed.bozo:
                host = urlsplit(feed_url).hostname or "unknown host"
                logger.warning("RSS feed could not be fully parsed", extra={"feed_host": host})
                issues.append(f"Could not fully parse configured news feed at {host}.")
            for entry in parsed.entries[:20]:
                title = str(entry.get("title", "")).strip()
                link = str(entry.get("link", "")).strip()
                summary = str(entry.get("summary", "")).strip()
                if (
                    not title
                    or not is_http_url(link)
                    or not _mentions_ticker(ticker, f"{title} {summary}")
                ):
                    continue
                published = None
                date_struct = entry.get("published_parsed") or entry.get("updated_parsed")
                date_string = entry.get("published") or entry.get("updated")
                if date_struct:
                    published = datetime(*date_struct[:6], tzinfo=UTC)
                elif date_string:
                    try:
                        published = parsedate_to_datetime(date_string)
                    except (TypeError, ValueError, OverflowError):
                        try:
                            published = datetime.fromisoformat(
                                str(date_string).replace("Z", "+00:00")
                            )
                        except ValueError:
                            logger.debug("Ignoring invalid RSS publication date")
                    if published is not None and published.tzinfo is None:
                        published = published.replace(tzinfo=UTC)
                if published is None:
                    issues.append(f"Publication date unavailable for news item: {title}")
                elif datetime.now(UTC) - published > self._news_max_age:
                    continue
                items.append(
                    NewsItem(
                        title=title,
                        summary=summary[:4000],
                        url=link,
                        published_at=published,
                        source_id=source_id(link),
                    )
                )
        if not items:
            issues.append(f"No matching news items were collected for {ticker}.")
        return CollectedData(news=items, issues=issues)
