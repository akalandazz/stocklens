"""SQLAlchemy table definitions; the schema itself is created by db/migrations."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class PipelineRunRow(Base):
    __tablename__ = "pipeline_runs"
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    summary: Mapped[dict] = mapped_column(JSONB, nullable=False)


class CompanySnapshotRow(Base):
    __tablename__ = "company_snapshots"
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("pipeline_runs.id"), nullable=False
    )
    ticker: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)


class AnalysisResultRow(Base):
    __tablename__ = "analysis_results"
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("pipeline_runs.id"), nullable=False
    )
    ticker: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)


class SourceReferenceRow(Base):
    __tablename__ = "source_references"
    __table_args__ = (UniqueConstraint("run_id", "ticker", "source_id"),)
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("pipeline_runs.id"), nullable=False
    )
    ticker: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    source_id: Mapped[str] = mapped_column(String(64), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)


class PortfolioReportRow(Base):
    __tablename__ = "portfolio_reports"
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("pipeline_runs.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    html_path: Mapped[str | None] = mapped_column(Text)


# ---------------------------------------------------------------------------------------------
# Growth stock discovery (independent of the research tables above). Every row except
# discovery_companies belongs to one discovery run, so history and restatements are kept.
# ---------------------------------------------------------------------------------------------


class DiscoveryRunRow(Base):
    __tablename__ = "discovery_runs"
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    scoring_version: Mapped[str] = mapped_column(String(40), nullable=False)
    config_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    config: Mapped[dict] = mapped_column(JSONB, nullable=False)
    summary: Mapped[dict] = mapped_column(JSONB, nullable=False)


class DiscoveryCompanyRow(Base):
    """Latest known identity of each company ever discovered."""

    __tablename__ = "discovery_companies"
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    exchange: Mapped[str | None] = mapped_column(String(32))
    sector: Mapped[str | None] = mapped_column(Text)
    industry: Mapped[str | None] = mapped_column(Text)
    cik: Mapped[str | None] = mapped_column(String(16))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class DiscoveryCandidateRow(Base):
    __tablename__ = "discovery_candidates"
    __table_args__ = (UniqueConstraint("run_id", "symbol"),)
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("discovery_runs.id"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    stage: Mapped[str] = mapped_column(String(40), nullable=False)
    screening_rank: Mapped[int | None] = mapped_column(Integer)
    rejection_reasons: Mapped[list] = mapped_column(JSONB, nullable=False)
    preferences: Mapped[dict] = mapped_column(JSONB, nullable=False)
    data_flags: Mapped[list] = mapped_column(JSONB, nullable=False)
    notes: Mapped[list] = mapped_column(JSONB, nullable=False)
    market: Mapped[dict | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class DiscoveryCandidateThemeRow(Base):
    __tablename__ = "discovery_candidate_themes"
    __table_args__ = (UniqueConstraint("run_id", "symbol", "theme"),)
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("discovery_runs.id"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    theme: Mapped[str] = mapped_column(String(64), nullable=False)
    match_reason: Mapped[str] = mapped_column(Text, nullable=False)


class DiscoveryFinancialPeriodRow(Base):
    __tablename__ = "discovery_financial_periods"
    __table_args__ = (UniqueConstraint("run_id", "symbol", "source", "period_type", "period_end"),)
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("discovery_runs.id"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    period_type: Mapped[str] = mapped_column(String(10), nullable=False)
    fiscal_year: Mapped[int | None] = mapped_column(Integer)
    fiscal_period: Mapped[str | None] = mapped_column(String(8))
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    filing_date: Mapped[date | None] = mapped_column(Date)
    currency: Mapped[str | None] = mapped_column(String(8))
    revenue: Mapped[Decimal | None] = mapped_column(Numeric)
    gross_profit: Mapped[Decimal | None] = mapped_column(Numeric)
    operating_income: Mapped[Decimal | None] = mapped_column(Numeric)
    net_income: Mapped[Decimal | None] = mapped_column(Numeric)
    ebitda: Mapped[Decimal | None] = mapped_column(Numeric)
    eps_diluted: Mapped[Decimal | None] = mapped_column(Numeric)
    shares_diluted: Mapped[Decimal | None] = mapped_column(Numeric)
    operating_cash_flow: Mapped[Decimal | None] = mapped_column(Numeric)
    capital_expenditure: Mapped[Decimal | None] = mapped_column(Numeric)
    acquisitions: Mapped[Decimal | None] = mapped_column(Numeric)
    total_debt: Mapped[Decimal | None] = mapped_column(Numeric)
    cash_and_equivalents: Mapped[Decimal | None] = mapped_column(Numeric)
    total_equity: Mapped[Decimal | None] = mapped_column(Numeric)
    flags: Mapped[list] = mapped_column(JSONB, nullable=False)
    provenance: Mapped[dict] = mapped_column(JSONB, nullable=False)


class DiscoveryMetricRow(Base):
    __tablename__ = "discovery_metrics"
    __table_args__ = (UniqueConstraint("run_id", "symbol", "metric"),)
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("discovery_runs.id"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    metric: Mapped[str] = mapped_column(String(64), nullable=False)
    value: Mapped[Decimal | None] = mapped_column(Numeric)


class DiscoveryScoreRow(Base):
    __tablename__ = "discovery_scores"
    __table_args__ = (UniqueConstraint("run_id", "symbol", "score_type"),)
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("discovery_runs.id"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    score_type: Mapped[str] = mapped_column(String(20), nullable=False)
    scoring_version: Mapped[str] = mapped_column(String(40), nullable=False)
    scored: Mapped[bool] = mapped_column(Boolean, nullable=False)
    total: Mapped[Decimal | None] = mapped_column(Numeric)
    coverage: Mapped[Decimal] = mapped_column(Numeric, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)


class DiscoveryScoreComponentRow(Base):
    __tablename__ = "discovery_score_components"
    __table_args__ = (UniqueConstraint("score_id", "component"),)
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    score_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("discovery_scores.id"), nullable=False
    )
    component: Mapped[str] = mapped_column(String(40), nullable=False)
    points: Mapped[Decimal] = mapped_column(Numeric, nullable=False)
    max_points: Mapped[Decimal] = mapped_column(Numeric, nullable=False)
    has_data: Mapped[bool] = mapped_column(Boolean, nullable=False)
    absolute_value: Mapped[Decimal | None] = mapped_column(Numeric)
    percentile: Mapped[Decimal | None] = mapped_column(Numeric)
