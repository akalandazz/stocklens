import os
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select

from db.discovery_repository import PostgresDiscoveryRepository
from db.research_repository import PostgresResearchRepository
from db.tables import Base, DiscoveryFinancialPeriodRow
from discovery.models import (
    Candidate,
    CandidateScore,
    CandidateStatus,
    CompanyListing,
    DiscoveryRun,
    FinancialPeriod,
    FinancialStatements,
    GrowthMetrics,
    PeriodType,
    Provenance,
    ScoreComponent,
    ScoreType,
)
from discovery.scoring import SCORING_VERSION
from models import RunStatus
from research.models import ResearchRun

DATABASE_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="Set TEST_DATABASE_URL to an isolated test database"
)


def test_pipeline_run_round_trips_through_postgres() -> None:
    assert DATABASE_URL is not None
    engine = create_engine(DATABASE_URL)
    repository = PostgresResearchRepository(DATABASE_URL)
    run = ResearchRun(id=uuid4(), started_at=datetime.now(UTC), summary={"integration": True})
    try:
        Base.metadata.create_all(engine)
        repository.save_run(run)
        run.status = RunStatus.COMPLETED
        run.finished_at = datetime.now(UTC)
        repository.save_run(run)
    finally:
        repository.close()
        Base.metadata.drop_all(engine)
        engine.dispose()


def _discovery_candidate() -> Candidate:
    provenance = Provenance(provider="fmp", endpoint="/stable/income-statement?symbol=ABC")
    period = FinancialPeriod(
        period_type=PeriodType.ANNUAL,
        fiscal_year=2025,
        period_end=date(2025, 12, 31),
        filing_date=date(2026, 2, 20),
        revenue=Decimal("1234567.89"),
        operating_income=Decimal(-5),
        provenance=provenance,
    )
    component = ScoreComponent(
        name="revenue_growth",
        max_points=Decimal(20),
        points=Decimal("12.50"),
        has_data=True,
        absolute=Decimal("0.625"),
    )
    return Candidate(
        symbol="ABC",
        status=CandidateStatus.SCORED,
        stage="score_candidates",
        themes={"robotics": "industry"},
        listing=CompanyListing(
            symbol="ABC", name="ABC Corp", exchange="NASDAQ", provenance=provenance
        ),
        statements=FinancialStatements(symbol="ABC", annual=[period]),
        metrics=GrowthMetrics(revenue_yoy=Decimal("0.25"), annual_periods=1),
        growth_score=CandidateScore(
            score_type=ScoreType.GROWTH,
            scoring_version=SCORING_VERSION,
            scored=True,
            total=Decimal("12.50"),
            coverage=Decimal(1),
            components=[component],
        ),
        screening_rank=1,
    )


def test_discovery_run_and_candidate_round_trip_through_postgres() -> None:
    assert DATABASE_URL is not None
    engine = create_engine(DATABASE_URL)
    repository = PostgresDiscoveryRepository(DATABASE_URL)
    run = DiscoveryRun(scoring_version=SCORING_VERSION, config_fingerprint="abc123")
    try:
        Base.metadata.create_all(engine)
        repository.save_run(run)
        repository.save_candidate(run.id, _discovery_candidate())
        # A second run upserts the shared company row instead of failing on it.
        second = DiscoveryRun(scoring_version=SCORING_VERSION, config_fingerprint="abc123")
        repository.save_run(second)
        repository.save_candidate(second.id, _discovery_candidate())
        run.status = RunStatus.COMPLETED
        run.finished_at = datetime.now(UTC)
        repository.save_run(run)
        with engine.connect() as connection:
            revenue = connection.scalar(
                select(DiscoveryFinancialPeriodRow.revenue).where(
                    DiscoveryFinancialPeriodRow.run_id == run.id
                )
            )
        assert revenue == Decimal("1234567.89")
    finally:
        repository.close()
        Base.metadata.drop_all(engine)
        engine.dispose()
