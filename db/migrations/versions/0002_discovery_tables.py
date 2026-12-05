"""Create growth stock discovery tables."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002_discovery_tables"
down_revision = "0001_research_tables"
branch_labels = None
depends_on = None

# Spelled out rather than imported: a migration must not change when application code does.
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


def _id() -> sa.Column:
    return sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True)


def _run_id() -> sa.Column:
    return sa.Column(
        "run_id",
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("discovery_runs.id"),
        nullable=False,
    )


def _symbol() -> sa.Column:
    return sa.Column("symbol", sa.String(32), nullable=False, index=True)


def upgrade() -> None:
    op.create_table(
        "discovery_runs",
        _id(),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("scoring_version", sa.String(40), nullable=False),
        sa.Column("config_fingerprint", sa.String(64), nullable=False),
        sa.Column("config", postgresql.JSONB, nullable=False),
        sa.Column("summary", postgresql.JSONB, nullable=False),
    )
    op.create_table(
        "discovery_companies",
        sa.Column("symbol", sa.String(32), primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("exchange", sa.String(32)),
        sa.Column("sector", sa.Text),
        sa.Column("industry", sa.Text),
        sa.Column("cik", sa.String(16)),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "discovery_candidates",
        _id(),
        _run_id(),
        _symbol(),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("stage", sa.String(40), nullable=False),
        sa.Column("screening_rank", sa.Integer),
        sa.Column("rejection_reasons", postgresql.JSONB, nullable=False),
        sa.Column("preferences", postgresql.JSONB, nullable=False),
        sa.Column("data_flags", postgresql.JSONB, nullable=False),
        sa.Column("notes", postgresql.JSONB, nullable=False),
        sa.Column("market", postgresql.JSONB),
        sa.Column("error", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("run_id", "symbol"),
    )
    op.create_table(
        "discovery_candidate_themes",
        _id(),
        _run_id(),
        _symbol(),
        sa.Column("theme", sa.String(64), nullable=False),
        sa.Column("match_reason", sa.Text, nullable=False),
        sa.UniqueConstraint("run_id", "symbol", "theme"),
    )
    op.create_table(
        "discovery_financial_periods",
        _id(),
        _run_id(),
        _symbol(),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("period_type", sa.String(10), nullable=False),
        sa.Column("fiscal_year", sa.Integer),
        sa.Column("fiscal_period", sa.String(8)),
        sa.Column("period_end", sa.Date, nullable=False),
        sa.Column("filing_date", sa.Date),
        sa.Column("currency", sa.String(8)),
        *(sa.Column(name, sa.Numeric) for name in LINE_ITEMS),
        sa.Column("flags", postgresql.JSONB, nullable=False),
        sa.Column("provenance", postgresql.JSONB, nullable=False),
        sa.UniqueConstraint("run_id", "symbol", "source", "period_type", "period_end"),
    )
    op.create_table(
        "discovery_metrics",
        _id(),
        _run_id(),
        _symbol(),
        sa.Column("metric", sa.String(64), nullable=False),
        sa.Column("value", sa.Numeric),
        sa.UniqueConstraint("run_id", "symbol", "metric"),
    )
    op.create_table(
        "discovery_scores",
        _id(),
        _run_id(),
        _symbol(),
        sa.Column("score_type", sa.String(20), nullable=False),
        sa.Column("scoring_version", sa.String(40), nullable=False),
        sa.Column("scored", sa.Boolean, nullable=False),
        sa.Column("total", sa.Numeric),
        sa.Column("coverage", sa.Numeric, nullable=False),
        sa.Column("reason", sa.Text),
        sa.UniqueConstraint("run_id", "symbol", "score_type"),
    )
    op.create_table(
        "discovery_score_components",
        _id(),
        sa.Column(
            "score_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("discovery_scores.id"),
            nullable=False,
        ),
        sa.Column("component", sa.String(40), nullable=False),
        sa.Column("points", sa.Numeric, nullable=False),
        sa.Column("max_points", sa.Numeric, nullable=False),
        sa.Column("has_data", sa.Boolean, nullable=False),
        sa.Column("absolute_value", sa.Numeric),
        sa.Column("percentile", sa.Numeric),
        sa.UniqueConstraint("score_id", "component"),
    )


def downgrade() -> None:
    op.drop_table("discovery_score_components")
    op.drop_table("discovery_scores")
    op.drop_table("discovery_metrics")
    op.drop_table("discovery_financial_periods")
    op.drop_table("discovery_candidate_themes")
    op.drop_table("discovery_candidates")
    op.drop_table("discovery_companies")
    op.drop_table("discovery_runs")
