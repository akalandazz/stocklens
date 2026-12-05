"""Domain models for the growth stock discovery engine.

Financial amounts and ratios are ``Decimal``. A value the provider did not report is ``None``,
never zero, so every calculation can tell "missing" from "zero". Provider records carry
``Provenance`` (which provider and endpoint, and when).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from pydantic import Field, field_validator, model_validator

from models import ResearchModel, RunStatus


def _now() -> datetime:
    return datetime.now(UTC)


class PeriodType(StrEnum):
    ANNUAL = "annual"
    QUARTER = "quarter"


class CandidateStatus(StrEnum):
    DISCOVERED = "discovered"
    ELIGIBLE = "eligible"
    SCORED = "scored"
    REJECTED = "rejected"
    SKIPPED = "skipped"
    UNSCORED = "unscored"
    FAILED = "failed"


# A candidate in one of these states takes no further part in the run.
FINAL_STATUSES = frozenset(
    {
        CandidateStatus.REJECTED,
        CandidateStatus.SKIPPED,
        CandidateStatus.UNSCORED,
        CandidateStatus.FAILED,
    }
)


class ScoreType(StrEnum):
    GROWTH = "growth"
    QUALITY = "quality"


class Theme(ResearchModel):
    """An investment theme. A company joins it when the universe provider lists it under one of
    ``sectors``/``industries`` (and, if ``description_keywords`` is set, its description names
    one of them), or when it is in ``include_symbols``."""

    name: str = Field(min_length=1)
    sectors: list[str] = Field(default_factory=list)
    industries: list[str] = Field(default_factory=list)
    description_keywords: list[str] = Field(default_factory=list)
    include_symbols: list[str] = Field(default_factory=list)

    @field_validator("include_symbols")
    @classmethod
    def _upper_symbols(cls, value: list[str]) -> list[str]:
        return [symbol.strip().upper() for symbol in value if symbol.strip()]

    @model_validator(mode="after")
    def _has_criteria(self) -> Theme:
        if not (self.sectors or self.industries or self.include_symbols):
            raise ValueError(f"Theme {self.name} needs sectors, industries or include_symbols")
        return self


class Provenance(ResearchModel):
    provider: str
    # Path and public query parameters only; never an API key.
    endpoint: str
    retrieved_at: datetime = Field(default_factory=_now)


class UniverseQuery(ResearchModel):
    sectors: list[str] = Field(default_factory=list)
    industries: list[str] = Field(default_factory=list)
    exchanges: list[str]
    min_market_cap: Decimal
    limit: int = Field(ge=1)


class CompanyListing(ResearchModel):
    symbol: str
    name: str
    exchange: str | None = None
    sector: str | None = None
    industry: str | None = None
    market_cap: Decimal | None = None
    provenance: Provenance


class CompanyProfile(ResearchModel):
    symbol: str
    name: str
    exchange: str | None = None
    sector: str | None = None
    industry: str | None = None
    description: str | None = None
    cik: str | None = None
    country: str | None = None
    currency: str | None = None
    provenance: Provenance


class MarketData(ResearchModel):
    symbol: str
    price: Decimal | None = None
    market_cap: Decimal | None = None
    average_volume: Decimal | None = None
    currency: str | None = None
    provenance: Provenance

    @property
    def average_dollar_volume(self) -> Decimal | None:
        if self.price is None or self.average_volume is None:
            return None
        return self.price * self.average_volume


# Line items of a FinancialPeriod, in storage order.
LINE_ITEMS = (
    "revenue",
    "gross_profit",
    "operating_income",
    "net_income",
    "ebitda",
    "eps_diluted",
    "shares_diluted",
    "operating_cash_flow",
    "capital_expenditure",
    "acquisitions",
    "total_debt",
    "cash_and_equivalents",
    "total_equity",
)


class FinancialPeriod(ResearchModel):
    """One reported period. Sign conventions follow the provider: capital expenditure and cash
    spent on acquisitions are negative."""

    period_type: PeriodType
    fiscal_year: int | None = None
    fiscal_period: str | None = None
    period_end: date
    filing_date: date | None = None
    currency: str | None = None
    revenue: Decimal | None = None
    gross_profit: Decimal | None = None
    operating_income: Decimal | None = None
    net_income: Decimal | None = None
    ebitda: Decimal | None = None
    eps_diluted: Decimal | None = None
    shares_diluted: Decimal | None = None
    operating_cash_flow: Decimal | None = None
    capital_expenditure: Decimal | None = None
    acquisitions: Decimal | None = None
    total_debt: Decimal | None = None
    cash_and_equivalents: Decimal | None = None
    total_equity: Decimal | None = None
    flags: list[str] = Field(default_factory=list)
    provenance: Provenance


class FinancialStatements(ResearchModel):
    """What one financial data provider returned for one symbol. ``issues`` holds expected
    gaps, such as quarterly statements the provider plan does not include."""

    symbol: str
    annual: list[FinancialPeriod] = Field(default_factory=list)
    quarterly: list[FinancialPeriod] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)


class NormalizedFinancials(ResearchModel):
    """Periods sorted oldest first, one per period end, split-adjusted and flagged."""

    symbol: str
    annual: list[FinancialPeriod] = Field(default_factory=list)
    quarterly: list[FinancialPeriod] = Field(default_factory=list)
    # Periods from the verification provider, kept for persistence and audit.
    verification_annual: list[FinancialPeriod] = Field(default_factory=list)
    latest_filing_date: date | None = None
    flags: list[str] = Field(default_factory=list)


class GrowthMetrics(ResearchModel):
    """Deterministic metrics computed in Python from normalized periods. Ratios are fractions
    (0.25 means 25%). ``None`` means the inputs were missing or not meaningful."""

    latest_period_end: date | None = None
    latest_revenue: Decimal | None = None
    annual_periods: int = 0
    quarterly_periods: int = 0
    revenue_yoy: Decimal | None = None
    revenue_cagr_3y: Decimal | None = None
    revenue_ttm_yoy: Decimal | None = None
    revenue_acceleration: Decimal | None = None
    operating_income_growth: Decimal | None = None
    eps_growth: Decimal | None = None
    gross_margin: Decimal | None = None
    gross_margin_change: Decimal | None = None
    operating_margin: Decimal | None = None
    operating_margin_change: Decimal | None = None
    free_cash_flow: Decimal | None = None
    fcf_margin: Decimal | None = None
    fcf_margin_change: Decimal | None = None
    net_debt: Decimal | None = None
    net_debt_to_ebitda: Decimal | None = None
    debt_to_equity: Decimal | None = None
    share_dilution: Decimal | None = None
    growth_consistency: Decimal | None = None
    flags: list[str] = Field(default_factory=list)

    def numeric_values(self) -> dict[str, Decimal | None]:
        """Every Decimal metric by name, for persistence."""
        skip = {"flags", "latest_period_end", "annual_periods", "quarterly_periods"}
        return {name: value for name, value in self if name not in skip}


class RejectionReason(ResearchModel):
    code: str
    detail: str


class ScoreComponent(ResearchModel):
    name: str
    max_points: Decimal
    points: Decimal
    has_data: bool
    # 0..1 score from the absolute thresholds, before blending with the peer percentile.
    absolute: Decimal | None = None
    # 0..1 midrank among peers; None when the peer group was too small or data was missing.
    percentile: Decimal | None = None


class CandidateScore(ResearchModel):
    score_type: ScoreType
    scoring_version: str
    scored: bool
    total: Decimal | None = None
    coverage: Decimal
    components: list[ScoreComponent] = Field(default_factory=list)
    reason: str | None = None


class Candidate(ResearchModel):
    """Everything the discovery run learns about one symbol, filled in step by step."""

    symbol: str
    status: CandidateStatus = CandidateStatus.DISCOVERED
    # The last step that changed this candidate.
    stage: str = "discover_companies"
    # Theme name -> why the company matched it, in configured theme order.
    themes: dict[str, str] = Field(default_factory=dict)
    listing: CompanyListing | None = None
    profile: CompanyProfile | None = None
    market: MarketData | None = None
    statements: FinancialStatements | None = None
    verification: FinancialStatements | None = None
    financials: NormalizedFinancials | None = None
    metrics: GrowthMetrics | None = None
    rejection_reasons: list[RejectionReason] = Field(default_factory=list)
    preferences: dict[str, bool | None] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)
    growth_score: CandidateScore | None = None
    quality_score: CandidateScore | None = None
    screening_rank: int | None = None
    error: str | None = None

    @property
    def active(self) -> bool:
        return self.status not in FINAL_STATUSES

    @property
    def peer_group(self) -> str | None:
        """The first matched theme in configured order."""
        return next(iter(self.themes), None)


class DiscoveryRun(ResearchModel):
    id: UUID = Field(default_factory=uuid4)
    started_at: datetime = Field(default_factory=_now)
    finished_at: datetime | None = None
    status: RunStatus = RunStatus.RUNNING
    scoring_version: str
    config_fingerprint: str
    config: dict[str, Any] = Field(default_factory=dict)
    summary: dict[str, Any] = Field(default_factory=dict)


class DigestEntry(ResearchModel):
    """One ranked candidate in the run digest. Numbers come from the scoring, never from text."""

    rank: int = Field(ge=1)
    symbol: str
    name: str | None = None
    theme: str | None = None
    growth_score: Decimal | None = None
    coverage: Decimal | None = None


class DiscoveryDigest(ResearchModel):
    """A short summary of one discovery run, sent to a notifier. Ranks are a screening order
    for further research, not a recommendation."""

    run_id: UUID
    started_at: datetime
    scoring_version: str
    discovered: int = Field(ge=0)
    by_status: dict[str, int] = Field(default_factory=dict)
    top_ranked: list[DigestEntry] = Field(default_factory=list)
    ranked_total: int = Field(ge=0)
    failed_symbols: list[str] = Field(default_factory=list)
    issue_count: int = Field(ge=0)
