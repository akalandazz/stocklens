from __future__ import annotations

import logging
from decimal import Decimal

from discovery.interfaces import CompanyUniverseProvider
from discovery.models import Candidate, CompanyListing, Theme, UniverseQuery
from discovery.steps.base import DiscoveryContext, DiscoveryStep

logger = logging.getLogger(__name__)


class DiscoverCompaniesStep(DiscoveryStep):
    """Ask the universe provider for each theme's companies and merge them by symbol.

    Writes ``ctx.candidates``: one DISCOVERED candidate per symbol with every theme that listed
    it and why. Each theme keeps its ``max_companies_per_theme`` largest listings by market cap;
    its ``include_symbols`` are always added. A theme whose query fails adds an issue; the step
    fails only when every theme query failed.
    """

    name = "discover_companies"

    def __init__(
        self,
        universe: CompanyUniverseProvider,
        themes: list[Theme],
        *,
        exchanges: list[str],
        min_market_cap: Decimal,
        max_companies_per_theme: int,
    ) -> None:
        if not themes:
            raise ValueError("DiscoverCompaniesStep needs at least one theme")
        names = [theme.name for theme in themes]
        if len(set(names)) != len(names):
            raise ValueError("Theme names must be unique")
        if not exchanges:
            raise ValueError("DiscoverCompaniesStep needs at least one exchange")
        if max_companies_per_theme < 1:
            raise ValueError("max_companies_per_theme must be at least 1")
        self._universe = universe
        self._themes = list(themes)
        self._exchanges = list(exchanges)
        self._min_market_cap = min_market_cap
        self._max_per_theme = max_companies_per_theme

    def run(self, ctx: DiscoveryContext) -> None:
        failed: list[str] = []
        for theme in self._themes:
            try:
                listings = self._list(theme)
            except Exception as exc:
                logger.warning(
                    "Theme discovery failed",
                    extra={"theme": theme.name, "run_id": str(ctx.run.id)},
                    exc_info=exc,
                )
                ctx.issues.append(
                    f"Theme {theme.name} discovery failed: {type(exc).__name__}: {exc}"
                )
                failed.append(theme.name)
                listings = []
            for listing in listings:
                candidate = ctx.candidates.setdefault(
                    listing.symbol, Candidate(symbol=listing.symbol)
                )
                if candidate.listing is None:
                    candidate.listing = listing
                candidate.themes.setdefault(theme.name, _listing_reason(listing))
            for symbol in theme.include_symbols:
                candidate = ctx.candidates.setdefault(symbol, Candidate(symbol=symbol))
                candidate.themes.setdefault(theme.name, "configured symbol")
        if len(failed) == len(self._themes):
            raise RuntimeError("Every theme query failed: " + ", ".join(failed))
        logger.info(
            "Companies discovered",
            extra={"count": len(ctx.candidates), "run_id": str(ctx.run.id)},
        )

    def _list(self, theme: Theme) -> list[CompanyListing]:
        if not (theme.sectors or theme.industries):
            return []
        query = UniverseQuery(
            sectors=theme.sectors,
            industries=theme.industries,
            exchanges=self._exchanges,
            min_market_cap=self._min_market_cap,
            limit=self._max_per_theme,
        )
        unique: dict[str, CompanyListing] = {}
        for listing in self._universe.list_companies(query):
            unique.setdefault(listing.symbol, listing)
        ranked = sorted(
            unique.values(), key=lambda item: (-(item.market_cap or Decimal(0)), item.symbol)
        )
        return ranked[: self._max_per_theme]


def _listing_reason(listing: CompanyListing) -> str:
    parts = [part for part in (listing.sector, listing.industry) if part]
    return "listed under " + " / ".join(parts) if parts else "listed by universe provider"
