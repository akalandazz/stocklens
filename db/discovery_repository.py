"""PostgreSQL storage for discovery runs. Independent of the research repository: its own
port, engine and tables. Rows are only ever added per run (companies are upserted), so every
past run's periods, metrics and scores stay available for comparison."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import UUID, uuid4

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from db.tables import (
    DiscoveryCandidateRow,
    DiscoveryCandidateThemeRow,
    DiscoveryCompanyRow,
    DiscoveryFinancialPeriodRow,
    DiscoveryMetricRow,
    DiscoveryRunRow,
    DiscoveryScoreComponentRow,
    DiscoveryScoreRow,
)
from discovery.interfaces import DiscoveryRepository
from discovery.models import LINE_ITEMS, Candidate, DiscoveryRun, FinancialPeriod


class PostgresDiscoveryRepository(DiscoveryRepository):
    def __init__(self, database_url: str) -> None:
        self._engine = create_engine(database_url, pool_pre_ping=True)
        self._sessions = sessionmaker(self._engine, expire_on_commit=False)

    def close(self) -> None:
        self._engine.dispose()

    def save_run(self, run: DiscoveryRun) -> None:
        payload = run.model_dump(mode="json")
        with self._sessions.begin() as session:
            row = session.get(DiscoveryRunRow, run.id)
            if row is None:
                session.add(
                    DiscoveryRunRow(
                        id=run.id,
                        started_at=run.started_at,
                        finished_at=run.finished_at,
                        status=run.status.value,
                        scoring_version=run.scoring_version,
                        config_fingerprint=run.config_fingerprint,
                        config=payload["config"],
                        summary=payload["summary"],
                    )
                )
            else:
                row.finished_at = run.finished_at
                row.status = run.status.value
                row.summary = payload["summary"]

    def save_candidate(self, run_id: UUID, candidate: Candidate) -> None:
        now = datetime.now(UTC)
        symbol = candidate.symbol
        payload = candidate.model_dump(mode="json")
        with self._sessions.begin() as session:
            self._upsert_company(session, candidate, now)
            session.add(
                DiscoveryCandidateRow(
                    run_id=run_id,
                    symbol=symbol,
                    status=candidate.status.value,
                    stage=candidate.stage,
                    screening_rank=candidate.screening_rank,
                    rejection_reasons=payload["rejection_reasons"],
                    preferences=payload["preferences"],
                    data_flags=_data_flags(candidate),
                    notes=payload["notes"],
                    market=payload["market"],
                    error=candidate.error,
                    created_at=now,
                )
            )
            for theme, reason in candidate.themes.items():
                session.add(
                    DiscoveryCandidateThemeRow(
                        run_id=run_id, symbol=symbol, theme=theme, match_reason=reason
                    )
                )
            for period in _periods(candidate):
                session.add(_period_row(run_id, symbol, period))
            if candidate.metrics is not None:
                for metric, value in candidate.metrics.numeric_values().items():
                    session.add(
                        DiscoveryMetricRow(run_id=run_id, symbol=symbol, metric=metric, value=value)
                    )
            for score in (candidate.growth_score, candidate.quality_score):
                if score is None:
                    continue
                score_id = uuid4()
                session.add(
                    DiscoveryScoreRow(
                        id=score_id,
                        run_id=run_id,
                        symbol=symbol,
                        score_type=score.score_type.value,
                        scoring_version=score.scoring_version,
                        scored=score.scored,
                        total=score.total,
                        coverage=score.coverage,
                        reason=score.reason,
                    )
                )
                # No ORM relationship links the tables, so insert the score before its parts.
                session.flush()
                for component in score.components:
                    session.add(
                        DiscoveryScoreComponentRow(
                            score_id=score_id,
                            component=component.name,
                            points=component.points,
                            max_points=component.max_points,
                            has_data=component.has_data,
                            absolute_value=component.absolute,
                            percentile=component.percentile,
                        )
                    )

    @staticmethod
    def _upsert_company(session: Session, candidate: Candidate, now: datetime) -> None:
        sources = [source for source in (candidate.profile, candidate.listing) if source]
        name = next((s.name for s in sources if s.name), None)
        values = {
            field: next((getattr(s, field) for s in sources if getattr(s, field)), None)
            for field in ("exchange", "sector", "industry")
        }
        values["cik"] = candidate.profile.cik if candidate.profile else None
        row = session.get(DiscoveryCompanyRow, candidate.symbol)
        if row is None:
            session.add(
                DiscoveryCompanyRow(
                    symbol=candidate.symbol,
                    name=name or candidate.symbol,
                    first_seen_at=now,
                    last_seen_at=now,
                    **values,
                )
            )
            return
        row.last_seen_at = now
        if name:
            row.name = name
        for field, value in values.items():
            if value is not None:
                setattr(row, field, value)


def _periods(candidate: Candidate) -> list[FinancialPeriod]:
    """Normalized periods when normalization ran, otherwise the raw provider periods; one row
    per (source, period type, period end)."""
    if candidate.financials is not None:
        financials = candidate.financials
        periods = financials.annual + financials.quarterly + financials.verification_annual
    else:
        periods = []
        for statements in (candidate.statements, candidate.verification):
            if statements is not None:
                periods += statements.annual + statements.quarterly
    unique: dict[tuple[str, str, date], FinancialPeriod] = {}
    for period in periods:
        key = (period.provenance.provider, period.period_type.value, period.period_end)
        unique.setdefault(key, period)
    return list(unique.values())


def _period_row(run_id: UUID, symbol: str, period: FinancialPeriod) -> DiscoveryFinancialPeriodRow:
    return DiscoveryFinancialPeriodRow(
        run_id=run_id,
        symbol=symbol,
        source=period.provenance.provider,
        period_type=period.period_type.value,
        fiscal_year=period.fiscal_year,
        fiscal_period=period.fiscal_period,
        period_end=period.period_end,
        filing_date=period.filing_date,
        currency=period.currency,
        flags=period.flags,
        provenance=period.provenance.model_dump(mode="json"),
        **{name: getattr(period, name) for name in LINE_ITEMS},
    )


def _data_flags(candidate: Candidate) -> list[str]:
    if candidate.metrics is not None:
        return candidate.metrics.flags
    if candidate.financials is not None:
        return candidate.financials.flags
    return []
