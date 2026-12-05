from __future__ import annotations

import logging
from datetime import datetime
from urllib.parse import quote

import feedparser
import httpx

from research.interfaces import DataCollector
from research.models import CollectedData, SourceReference
from sources.research.common import is_http_url, source_id

logger = logging.getLogger(__name__)


class SecFilingsCollector(DataCollector):
    """Recent SEC EDGAR filings for the ticker."""

    def __init__(
        self,
        user_agent: str,
        *,
        timeout_seconds: float,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not user_agent.strip():
            raise ValueError("SEC requests need a User-Agent with contact details")
        self._user_agent = user_agent
        self._timeout = timeout_seconds
        self._transport = transport

    def collect(self, ticker: str) -> CollectedData:
        url = (
            "https://www.sec.gov/cgi-bin/browse-edgar"
            f"?action=getcompany&CIK={quote(ticker)}&type=&dateb=&owner=include&count=10&output=atom"
        )
        try:
            with httpx.Client(
                timeout=self._timeout,
                headers={"User-Agent": self._user_agent, "Accept": "application/atom+xml"},
                transport=self._transport,
            ) as client:
                response = client.get(url)
                response.raise_for_status()
                xml = response.text
        except httpx.HTTPError:
            logger.exception("SEC filing collection failed", extra={"ticker": ticker})
            return CollectedData(issues=[f"SEC filings could not be collected for {ticker}."])
        feed = feedparser.parse(xml)
        filings: list[SourceReference] = []
        for entry in feed.entries[:10]:
            link = str(entry.get("link", "")).strip()
            if not is_http_url(link):
                continue
            published = None
            if entry.get("updated"):
                try:
                    published = datetime.fromisoformat(entry.updated.replace("Z", "+00:00"))
                except ValueError:
                    pass
            filings.append(
                SourceReference(
                    id=source_id(link),
                    url=link,
                    title=str(entry.get("title", f"SEC filing for {ticker}")),
                    source_type="sec_filing",
                    published_at=published,
                )
            )
        issues = [] if filings else [f"No SEC filings were found for {ticker}."]
        return CollectedData(filings=filings, issues=issues)
