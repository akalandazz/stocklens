"""Ports of the discovery engine. Discovery steps depend only on these classes; each provider
adapter in ``sources/discovery/`` and the repository in ``db/`` inherits one or more of them.

Every method makes plain synchronous calls: no retries, sleeps or concurrency (AGENTS.md rule 8).
A method raises when its source failed; the calling step records that per symbol.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from uuid import UUID

from discovery.models import (
    Candidate,
    CompanyListing,
    CompanyProfile,
    DiscoveryDigest,
    DiscoveryRun,
    FinancialStatements,
    MarketData,
    UniverseQuery,
)


class CompanyUniverseProvider(ABC):
    @abstractmethod
    def list_companies(self, query: UniverseQuery) -> list[CompanyListing]:
        """Listed operating companies (no ETFs or funds) matching the query."""

    @abstractmethod
    def get_profile(self, symbol: str) -> CompanyProfile: ...


class MarketDataProvider(ABC):
    @abstractmethod
    def get_market_data(self, symbol: str) -> MarketData:
        """Latest price, market capitalisation and average daily share volume."""


class FinancialDataProvider(ABC):
    @abstractmethod
    def get_financials(
        self, symbol: str, *, annual_periods: int, quarterly_periods: int
    ) -> FinancialStatements:
        """Up to the requested number of most recent annual and quarterly periods. Report
        expected gaps in ``issues``; raise only when the source failed."""


class DiscoveryRepository(ABC):
    @abstractmethod
    def save_run(self, run: DiscoveryRun) -> None: ...

    @abstractmethod
    def save_candidate(self, run_id: UUID, candidate: Candidate) -> None:
        """Store everything known about one candidate in this run, in one transaction."""


class DiscoveryNotifier(ABC):
    @abstractmethod
    def send_digest(self, digest: DiscoveryDigest) -> None:
        """Deliver the run digest. Raise when delivery failed."""
