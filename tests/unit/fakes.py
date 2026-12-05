"""Fake services for step and pipeline tests. Each one implements the real interface."""

import calendar
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from discovery.interfaces import (
    CompanyUniverseProvider,
    DiscoveryNotifier,
    DiscoveryRepository,
    FinancialDataProvider,
    MarketDataProvider,
)
from discovery.models import (
    Candidate,
    CompanyListing,
    CompanyProfile,
    DiscoveryDigest,
    DiscoveryRun,
    FinancialPeriod,
    FinancialStatements,
    MarketData,
    PeriodType,
    Provenance,
    UniverseQuery,
)
from research.interfaces import (
    CompanyAnalyst,
    DataCollector,
    Notifier,
    PortfolioSynthesizer,
    ReportRenderer,
    ResearchRepository,
)
from research.models import (
    CollectedData,
    CompanyAnalysis,
    CompanyResult,
    CompanySnapshot,
    PortfolioAssessment,
    PortfolioReport,
    ResearchBundle,
    ResearchRun,
    SourcedClaim,
    SourceReference,
)

SOURCE = SourceReference(
    id="facts", url="https://example.com", title="Company facts", source_type="provider"
)


class FakeSnapshotCollector(DataCollector):
    """Fails for FAIL; returns a snapshot without a statement date for UNDATED."""

    def collect(self, ticker: str) -> CollectedData:
        if ticker == "FAIL":
            raise RuntimeError("provider unavailable")
        extra = {"as_of": None} if ticker == "UNDATED" else {}
        return CollectedData(
            snapshot=CompanySnapshot(
                ticker=ticker, company_name="Robotics Co", sources=[SOURCE], **extra
            )
        )


class FakeCollector(DataCollector):
    """Returns fixed data for every ticker, or raises ``error``."""

    def __init__(self, data: CollectedData | None = None, error: Exception | None = None):
        self._data = data or CollectedData()
        self._error = error

    def collect(self, ticker: str) -> CollectedData:
        if self._error is not None:
            raise self._error
        return self._data.model_copy(deep=True)


class FakeAnalyst(CompanyAnalyst):
    """Fails for ANALYSIS_FAIL."""

    def analyze(self, bundle: ResearchBundle) -> CompanyAnalysis:
        if bundle.snapshot.ticker == "ANALYSIS_FAIL":
            raise RuntimeError("analyst unavailable")
        claim = [SourcedClaim(text="Robotics business.", source_ids=["facts"])]
        return CompanyAnalysis(
            ticker=bundle.snapshot.ticker,
            company_name=bundle.snapshot.company_name,
            business_model=claim,
            robotics_exposure=claim,
            competitive_advantages=claim,
            growth_catalysts=claim,
            risks=claim,
            recent_developments=claim,
            sources=[],
        )


class FakeSynthesizer(PortfolioSynthesizer):
    def __init__(self, claim_source: str = "facts", error: Exception | None = None) -> None:
        self.calls: list[list[CompanyResult]] = []
        self._claim_source = claim_source
        self._error = error

    def synthesize(self, results: list[CompanyResult]) -> PortfolioAssessment:
        self.calls.append(list(results))
        if self._error is not None:
            raise self._error
        return PortfolioAssessment(
            comparative_assessment=[
                SourcedClaim(text="Qualitative comparison.", source_ids=[self._claim_source])
            ],
            caveats=["Model caveat"],
        )


class FakeResearchRepository(ResearchRepository):
    def __init__(self) -> None:
        self.runs: list[ResearchRun] = []
        self.snapshots: list[CompanySnapshot] = []
        self.analyses: list[tuple[str, CompanyAnalysis]] = []
        self.failures: list[tuple[str, str]] = []
        self.reports: list[tuple[PortfolioReport, str]] = []

    def save_run(self, run: ResearchRun) -> None:
        self.runs.append(run.model_copy(deep=True))

    def save_snapshot(self, run_id: UUID, snapshot: CompanySnapshot) -> None:
        self.snapshots.append(snapshot)

    def save_analysis(self, run_id: UUID, ticker: str, analysis: CompanyAnalysis) -> None:
        self.analyses.append((ticker, analysis))

    def save_failure(self, run_id: UUID, ticker: str, error: str) -> None:
        self.failures.append((ticker, error))

    def save_report(self, report: PortfolioReport, html_path: str) -> None:
        self.reports.append((report, html_path))


class FakeRenderer(ReportRenderer):
    def __init__(self, error: Exception | None = None) -> None:
        self._error = error

    def render(self, report: PortfolioReport) -> str:
        if self._error is not None:
            raise self._error
        return "/tmp/report.html"


class FakeNotifier(Notifier):
    def __init__(self, error: Exception | None = None) -> None:
        self.sent: list[str] = []
        self._error = error

    def send(self, report: PortfolioReport, html_path: str) -> None:
        if self._error is not None:
            raise self._error
        self.sent.append(html_path)


# --- Growth stock discovery -------------------------------------------------------------------

FAKE_PROVENANCE = Provenance(provider="fake", endpoint="/fake")


def _decimal(value: float | int | str | None) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def make_period(
    end: date,
    *,
    period_type: PeriodType = PeriodType.ANNUAL,
    filing_date: date | None = None,
    provider: str = "fake",
    **values: float | int | str | None,
) -> FinancialPeriod:
    """A period with the given line items; unspecified items are missing (None)."""
    return FinancialPeriod(
        period_type=period_type,
        period_end=end,
        filing_date=filing_date or end + timedelta(days=40),
        currency="USD",
        provenance=Provenance(provider=provider, endpoint="/fake"),
        **{name: _decimal(value) for name, value in values.items()},
    )


def annual_periods(
    revenues: list[float | int | None], *, first_year: int = 2021, **series: list
) -> list[FinancialPeriod]:
    """Calendar-year periods; each keyword is a list of values aligned with ``revenues``."""
    return [
        make_period(
            date(first_year + index, 12, 31),
            revenue=revenue,
            **{name: values[index] for name, values in series.items()},
        )
        for index, revenue in enumerate(revenues)
    ]


def quarter_ends(count: int, last: date) -> list[date]:
    """``count`` consecutive calendar quarter ends, oldest first, ending with ``last``."""
    ends = []
    year, month = last.year, last.month
    for _ in range(count):
        ends.append(date(year, month, calendar.monthrange(year, month)[1]))
        month -= 3
        if month <= 0:
            month += 12
            year -= 1
    return sorted(ends)


def _last_quarter_end(on_or_before: date) -> date:
    month = ((on_or_before.month - 1) // 3) * 3 + 3
    end = date(on_or_before.year, month, calendar.monthrange(on_or_before.year, month)[1])
    return end if end <= on_or_before else quarter_ends(2, end)[0]


def quarterly_periods(revenues: list[float | int | None], *, last: date) -> list[FinancialPeriod]:
    return [
        make_period(end, period_type=PeriodType.QUARTER, revenue=revenue)
        for end, revenue in zip(quarter_ends(len(revenues), last), revenues, strict=True)
    ]


def company_statements(
    symbol: str,
    *,
    as_of: date,
    growth: float = 0.25,
    operating_margin: float = 0.15,
    fcf_margin: float = 0.18,
    total_debt: float = 50,
    cash: float = 300,
) -> FinancialStatements:
    """Five full years ending the year before ``as_of`` plus the eight quarters before it,
    revenue compounding at ``growth``; the latest filing is recent relative to ``as_of``."""
    first_year = as_of.year - 5

    def revenue(year: int) -> float:
        return round(1000 * (1 + growth) ** (year - first_year), 4)

    annual = []
    for year in range(first_year, first_year + 5):
        sales = revenue(year)
        annual.append(
            make_period(
                date(year, 12, 31),
                revenue=sales,
                gross_profit=round(sales * 0.6, 4),
                operating_income=round(sales * operating_margin, 4),
                net_income=round(sales * operating_margin * 0.8, 4),
                ebitda=round(sales * (operating_margin + 0.05), 4),
                eps_diluted=round(sales * operating_margin * 0.008, 4),
                shares_diluted=100,
                operating_cash_flow=round(sales * (fcf_margin + 0.03), 4),
                capital_expenditure=round(-sales * 0.03, 4),
                total_debt=total_debt,
                cash_and_equivalents=cash,
                total_equity=1000,
            )
        )
    last_quarter = _last_quarter_end(as_of - timedelta(days=30))
    quarterly = [
        make_period(
            end,
            period_type=PeriodType.QUARTER,
            filing_date=min(end + timedelta(days=40), as_of),
            revenue=round(revenue(end.year) / 4, 4),
        )
        for end in quarter_ends(8, last_quarter)
    ]
    return FinancialStatements(symbol=symbol, annual=annual, quarterly=quarterly)


def make_listing(
    symbol: str, *, industry: str = "Industrial - Machinery", market_cap: float = 5e9
) -> CompanyListing:
    return CompanyListing(
        symbol=symbol,
        name=f"{symbol} Inc",
        exchange="NASDAQ",
        sector="Industrials",
        industry=industry,
        market_cap=_decimal(market_cap),
        provenance=FAKE_PROVENANCE,
    )


class FakeUniverseProvider(CompanyUniverseProvider):
    """Lists every listing whose industry is queried; raises for an industry in
    ``failing_industries`` and for a profile of a symbol in ``failing_profiles``."""

    def __init__(
        self,
        listings: list[CompanyListing],
        *,
        failing_industries: tuple[str, ...] = (),
        failing_profiles: tuple[str, ...] = (),
        descriptions: dict[str, str] | None = None,
        exchanges: dict[str, str] | None = None,
    ) -> None:
        self._listings = listings
        self._failing_industries = failing_industries
        self._failing_profiles = failing_profiles
        self._descriptions = descriptions or {}
        self._exchanges = exchanges or {}
        self.queries: list[UniverseQuery] = []

    def list_companies(self, query: UniverseQuery) -> list[CompanyListing]:
        self.queries.append(query)
        if any(industry in self._failing_industries for industry in query.industries):
            raise RuntimeError("screener unavailable")
        return [item for item in self._listings if item.industry in query.industries]

    def get_profile(self, symbol: str) -> CompanyProfile:
        if symbol in self._failing_profiles:
            raise RuntimeError("profile unavailable")
        return CompanyProfile(
            symbol=symbol,
            name=f"{symbol} Inc",
            exchange=self._exchanges.get(symbol, "NASDAQ"),
            description=self._descriptions.get(symbol, "Industrial robotics and automation."),
            provenance=FAKE_PROVENANCE,
        )


class FakeMarketDataProvider(MarketDataProvider):
    def __init__(self, market_caps: dict[str, float] | None = None) -> None:
        self._market_caps = market_caps or {}

    def get_market_data(self, symbol: str) -> MarketData:
        return MarketData(
            symbol=symbol,
            price=Decimal("50"),
            market_cap=_decimal(self._market_caps.get(symbol, 5e9)),
            average_volume=Decimal("1000000"),
            provenance=FAKE_PROVENANCE,
        )


class FakeFinancialDataProvider(FinancialDataProvider):
    """Returns the statements given per symbol; raises for any other symbol."""

    def __init__(self, statements: dict[str, FinancialStatements]) -> None:
        self._statements = statements
        self.calls: list[str] = []

    def get_financials(
        self, symbol: str, *, annual_periods: int, quarterly_periods: int
    ) -> FinancialStatements:
        self.calls.append(symbol)
        if symbol not in self._statements:
            raise RuntimeError(f"no statements for {symbol}")
        return self._statements[symbol].model_copy(deep=True)


class FakeDiscoveryRepository(DiscoveryRepository):
    def __init__(self, failing_symbols: tuple[str, ...] = ()) -> None:
        self.runs: list[DiscoveryRun] = []
        self.candidates: list[Candidate] = []
        self._failing_symbols = failing_symbols

    def save_run(self, run: DiscoveryRun) -> None:
        self.runs.append(run.model_copy(deep=True))

    def save_candidate(self, run_id: UUID, candidate: Candidate) -> None:
        if candidate.symbol in self._failing_symbols:
            raise RuntimeError("database unavailable")
        self.candidates.append(candidate.model_copy(deep=True))


class FakeDiscoveryNotifier(DiscoveryNotifier):
    def __init__(self, error: Exception | None = None) -> None:
        self.digests: list[DiscoveryDigest] = []
        self._error = error

    def send_digest(self, digest: DiscoveryDigest) -> None:
        if self._error is not None:
            raise self._error
        self.digests.append(digest)
