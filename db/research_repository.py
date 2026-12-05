from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from db.tables import (
    AnalysisResultRow,
    CompanySnapshotRow,
    PipelineRunRow,
    PortfolioReportRow,
    SourceReferenceRow,
)
from research.interfaces import ResearchRepository
from research.models import (
    CompanyAnalysis,
    CompanySnapshot,
    PortfolioReport,
    ResearchRun,
    SourceReference,
)


class PostgresResearchRepository(ResearchRepository):
    def __init__(self, database_url: str) -> None:
        self._engine = create_engine(database_url, pool_pre_ping=True)
        self._sessions = sessionmaker(self._engine, expire_on_commit=False)

    def close(self) -> None:
        self._engine.dispose()

    def save_run(self, run: ResearchRun) -> None:
        with self._sessions.begin() as session:
            row = session.get(PipelineRunRow, run.id)
            if row is None:
                row = PipelineRunRow(
                    id=run.id,
                    started_at=run.started_at,
                    finished_at=run.finished_at,
                    status=run.status.value,
                    summary=run.summary,
                )
                session.add(row)
            else:
                row.finished_at = run.finished_at
                row.status = run.status.value
                row.summary = run.summary

    def save_snapshot(self, run_id: UUID, snapshot: CompanySnapshot) -> None:
        with self._sessions.begin() as session:
            session.add(
                CompanySnapshotRow(
                    run_id=run_id,
                    ticker=snapshot.ticker,
                    captured_at=datetime.now(UTC),
                    payload=snapshot.model_dump(mode="json"),
                )
            )
            self._save_sources(session, run_id, snapshot.ticker, snapshot.sources)

    def save_analysis(self, run_id: UUID, ticker: str, analysis: CompanyAnalysis) -> None:
        with self._sessions.begin() as session:
            session.add(
                AnalysisResultRow(
                    run_id=run_id,
                    ticker=ticker,
                    created_at=analysis.generated_at,
                    status="completed",
                    payload=analysis.model_dump(mode="json"),
                )
            )
            self._save_sources(session, run_id, ticker, analysis.sources)

    def save_failure(self, run_id: UUID, ticker: str, error: str) -> None:
        with self._sessions.begin() as session:
            session.add(
                AnalysisResultRow(
                    run_id=run_id,
                    ticker=ticker,
                    created_at=datetime.now(UTC),
                    status="failed",
                    payload={"error": error},
                )
            )

    @staticmethod
    def _save_sources(
        session: Session, run_id: UUID, ticker: str, sources: list[SourceReference]
    ) -> None:
        existing = set(
            (
                session.scalars(
                    select(SourceReferenceRow.source_id).where(
                        SourceReferenceRow.run_id == run_id,
                        SourceReferenceRow.ticker == ticker,
                    )
                )
            ).all()
        )
        for source in sources:
            if source.id in existing:
                continue
            existing.add(source.id)
            session.add(
                SourceReferenceRow(
                    run_id=run_id,
                    ticker=ticker,
                    source_id=source.id,
                    url=source.url,
                    title=source.title,
                    payload=source.model_dump(mode="json"),
                )
            )

    def save_report(self, report: PortfolioReport, html_path: str) -> None:
        with self._sessions.begin() as session:
            session.add(
                PortfolioReportRow(
                    run_id=report.run_id,
                    created_at=report.generated_at,
                    payload=report.model_dump(mode="json"),
                    html_path=html_path,
                )
            )
