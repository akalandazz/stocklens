from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, ClassVar
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field


class ResearchModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class RunStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"


class CompanyStatus(StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"


class SourceReference(ResearchModel):
    id: str
    url: str
    title: str
    source_type: str
    published_at: datetime | None = None
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class NewsItem(ResearchModel):
    title: str
    summary: str
    url: str
    published_at: datetime | None = None
    source_id: str


class CompanySnapshot(ResearchModel):
    ticker: str
    company_name: str
    currency: str | None = None
    # None when the provider returned no readable statement period date.
    as_of: datetime | None = Field(default_factory=lambda: datetime.now(UTC))
    market_data_as_of: datetime | None = None
    price: float | None = None
    market_cap: float | None = None
    revenue: float | None = None
    prior_revenue: float | None = None
    revenue_growth: float | None = None
    gross_margin: float | None = None
    operating_margin: float | None = None
    free_cash_flow: float | None = None
    total_debt: float | None = None
    cash: float | None = None
    pe_ratio: float | None = None
    ev_to_sales: float | None = None
    sources: list[SourceReference] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    stale: bool = False
    market_data_stale: bool = False


class CollectedData(ResearchModel):
    """What one data collector found for one ticker. A collector fills only the fields its
    source provides; ``issues`` holds gaps such as an unreachable feed."""

    snapshot: CompanySnapshot | None = None
    news: list[NewsItem] = Field(default_factory=list)
    filings: list[SourceReference] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)


class ResearchBundle(ResearchModel):
    snapshot: CompanySnapshot
    news: list[NewsItem] = Field(default_factory=list)
    filings: list[SourceReference] = Field(default_factory=list)
    collection_issues: list[str] = Field(default_factory=list)


class SourcedClaim(ResearchModel):
    text: str
    source_ids: list[str] = Field(min_length=1)


class CompanyAnalysis(ResearchModel):
    # The required claim sections, in report order. The single list every module uses.
    CLAIM_SECTIONS: ClassVar[tuple[str, ...]] = (
        "business_model",
        "robotics_exposure",
        "competitive_advantages",
        "growth_catalysts",
        "risks",
        "recent_developments",
    )

    ticker: str
    company_name: str
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    business_model: list[SourcedClaim]
    robotics_exposure: list[SourcedClaim]
    competitive_advantages: list[SourcedClaim]
    growth_catalysts: list[SourcedClaim]
    risks: list[SourcedClaim]
    recent_developments: list[SourcedClaim]
    limitations: list[str] = Field(default_factory=list)
    # Filled in by the pipeline from the collected evidence; analysts leave it empty.
    sources: list[SourceReference] = Field(default_factory=list)

    def all_claims(self) -> list[SourcedClaim]:
        return [claim for section in self.CLAIM_SECTIONS for claim in getattr(self, section)]


class CompanyResult(ResearchModel):
    ticker: str
    snapshot: CompanySnapshot | None = None
    analysis: CompanyAnalysis | None = None
    error: str | None = None
    status: CompanyStatus

    @property
    def completed(self) -> bool:
        return self.status == CompanyStatus.COMPLETED


class PortfolioAssessment(ResearchModel):
    """What a PortfolioSynthesizer produces; the pipeline builds the report around it."""

    comparative_assessment: list[SourcedClaim] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)


class PortfolioReport(ResearchModel):
    run_id: UUID
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    investment_horizon: str
    companies: list[CompanyResult]
    comparative_assessment: list[SourcedClaim] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)


class PipelineRun(ResearchModel):
    id: UUID = Field(default_factory=uuid4)
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime | None = None
    status: RunStatus = RunStatus.RUNNING
    summary: dict[str, Any] = Field(default_factory=dict)
