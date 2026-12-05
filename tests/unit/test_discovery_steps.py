from datetime import date
from decimal import Decimal

import pytest
from fakes import (
    FakeDiscoveryNotifier,
    FakeDiscoveryRepository,
    FakeFinancialDataProvider,
    FakeMarketDataProvider,
    FakeUniverseProvider,
    annual_periods,
    company_statements,
    make_listing,
    make_period,
)

from discovery.models import CandidateStatus, FinancialStatements, Theme
from discovery.pipeline import DiscoveryPipeline
from discovery.steps.base import DiscoveryContext, DiscoveryStep
from discovery.steps.collect import CollectFundamentalsStep
from discovery.steps.discover import DiscoverCompaniesStep
from discovery.steps.filter_universe import FilterUniverseStep
from discovery.steps.metrics import CalculateGrowthMetricsStep
from discovery.steps.normalize import NormalizeFinancialsStep
from discovery.steps.notify import NotifyDiscoveryStep
from discovery.steps.persist import PersistResultsStep
from discovery.steps.rank import RankCandidatesStep
from discovery.steps.score import ScoreCandidatesStep
from discovery.steps.screen import ScreenCandidatesStep
from models import RunStatus

AS_OF = date.today()
ROBOTICS = Theme(
    name="robotics", industries=["Industrial - Machinery"], description_keywords=["robotics"]
)
SOFTWARE = Theme(name="software", industries=["Software - Application"])
WEIGHTS = {
    "revenue_growth": 20,
    "acceleration": 10,
    "earnings": 15,
    "profitability": 15,
    "fcf": 15,
    "financial_health": 15,
    "dilution": 5,
    "consistency": 5,
}
EXCHANGES = ["NYSE", "NASDAQ"]


def _statements(**growth: float) -> dict[str, FinancialStatements]:
    return {
        symbol: company_statements(symbol, as_of=AS_OF, growth=g) for symbol, g in growth.items()
    }


def _pipeline(
    universe,
    financials,
    repository,
    *,
    verifier=None,
    market=None,
    batch_size: int = 10,
    themes: tuple[Theme, ...] = (ROBOTICS,),
) -> DiscoveryPipeline:
    steps: list[DiscoveryStep] = [
        DiscoverCompaniesStep(
            universe,
            list(themes),
            exchanges=EXCHANGES,
            min_market_cap=Decimal("3e8"),
            max_companies_per_theme=10,
        ),
        FilterUniverseStep(
            universe,
            market or FakeMarketDataProvider(),
            list(themes),
            exchanges=EXCHANGES,
            min_market_cap=Decimal("3e8"),
            min_avg_dollar_volume=Decimal("1e6"),
            batch_size=batch_size,
        ),
        CollectFundamentalsStep(financials, verifier, annual_periods=5, quarterly_periods=8),
        NormalizeFinancialsStep(
            acquisition_revenue_ratio=Decimal("0.1"), verification_tolerance=Decimal("0.02")
        ),
        CalculateGrowthMetricsStep(),
        ScreenCandidatesStep(
            min_history_years=3,
            max_filing_age_days=200,
            revenue_yoy_min=Decimal("0.1"),
            revenue_cagr_min=Decimal("0.1"),
            max_dilution=Decimal("0.05"),
            max_net_debt_to_ebitda=Decimal(3),
        ),
        ScoreCandidatesStep(
            weights=WEIGHTS,
            percentile_weight=Decimal("0.4"),
            min_peer_group_size=5,
            min_coverage=Decimal("0.7"),
        ),
        RankCandidatesStep(),
        PersistResultsStep(repository),
    ]
    return DiscoveryPipeline(steps, repository, run_config={"test": True})


def _run(symbols, statements, *, repository=None, **options) -> DiscoveryContext:
    universe = options.pop("universe", None) or FakeUniverseProvider(
        [make_listing(symbol) for symbol in symbols]
    )
    repository = repository or FakeDiscoveryRepository()
    financials = FakeFinancialDataProvider(statements)
    return _pipeline(universe, financials, repository, **options).run()


def test_discovery_scores_ranks_and_persists_every_candidate() -> None:
    repository = FakeDiscoveryRepository()

    ctx = _run(
        ["FAST", "MID", "SLOW"],
        _statements(FAST=0.4, MID=0.2, SLOW=0.05),
        repository=repository,
    )

    assert ctx.run.status == RunStatus.COMPLETED
    ranks = {s: c.screening_rank for s, c in ctx.candidates.items()}
    assert ranks == {"FAST": 1, "MID": 2, "SLOW": 3}
    slow = ctx.candidates["SLOW"]
    assert slow.status == CandidateStatus.SCORED
    assert slow.preferences["revenue_yoy"] is False
    assert slow.quality_score is not None and slow.quality_score.scored
    assert [c.symbol for c in repository.candidates] == ["FAST", "MID", "SLOW"]
    assert [run.status for run in repository.runs] == [RunStatus.RUNNING, RunStatus.COMPLETED]
    assert repository.runs[-1].summary["top_ranked"][0]["symbol"] == "FAST"
    assert ctx.run.config_fingerprint and ctx.run.scoring_version


def test_notify_sends_the_top_ranked_candidates_in_screening_order() -> None:
    ctx = _run(["BROKEN", "FAST", "MID", "SLOW"], _statements(FAST=0.4, MID=0.2, SLOW=0.05))
    notifier = FakeDiscoveryNotifier()

    NotifyDiscoveryStep(notifier, top_n=2).run(ctx)

    assert NotifyDiscoveryStep.critical is False
    [digest] = notifier.digests
    assert [(e.rank, e.symbol) for e in digest.top_ranked] == [(1, "FAST"), (2, "MID")]
    assert digest.ranked_total == 3
    assert digest.discovered == 4
    assert digest.by_status == {"failed": 1, "scored": 3}
    assert digest.failed_symbols == ["BROKEN"]
    assert digest.run_id == ctx.run.id
    fast = digest.top_ranked[0]
    assert fast.theme == "robotics"
    assert fast.growth_score == ctx.candidates["FAST"].growth_score.total
    assert fast.name


def test_notify_needs_a_positive_top_n() -> None:
    with pytest.raises(ValueError, match="top_n"):
        NotifyDiscoveryStep(FakeDiscoveryNotifier(), top_n=0)


def test_one_company_failing_does_not_stop_the_others() -> None:
    ctx = _run(["BROKEN", "FAST"], _statements(FAST=0.3))

    broken = ctx.candidates["BROKEN"]
    assert broken.status == CandidateStatus.FAILED
    assert broken.stage == "collect_fundamentals"
    assert broken.error == "RuntimeError: no statements for BROKEN"
    assert ctx.candidates["FAST"].screening_rank == 1
    assert ctx.run.status == RunStatus.PARTIAL
    assert ctx.run.summary["failed_symbols"] == {"BROKEN": broken.error}


def test_a_profile_failure_is_isolated_to_that_company() -> None:
    universe = FakeUniverseProvider(
        [make_listing("BROKEN"), make_listing("FAST")], failing_profiles=("BROKEN",)
    )

    ctx = _run([], _statements(FAST=0.3), universe=universe)

    assert ctx.candidates["BROKEN"].status == CandidateStatus.FAILED
    assert ctx.candidates["BROKEN"].stage == "filter_universe"
    assert ctx.candidates["FAST"].status == CandidateStatus.SCORED


def test_rejected_companies_keep_their_reasons_and_are_not_fetched() -> None:
    universe = FakeUniverseProvider(
        [make_listing("TINY"), make_listing("OFFTOPIC"), make_listing("FAST")],
        descriptions={"OFFTOPIC": "Makes office furniture."},
    )
    financials = FakeFinancialDataProvider(_statements(FAST=0.3))
    market = FakeMarketDataProvider({"TINY": 1e8})

    ctx = _pipeline(universe, financials, FakeDiscoveryRepository(), market=market).run()

    tiny, offtopic = ctx.candidates["TINY"], ctx.candidates["OFFTOPIC"]
    assert tiny.status == CandidateStatus.REJECTED
    assert [r.code for r in tiny.rejection_reasons] == ["market_cap_below_minimum"]
    assert [r.code for r in offtopic.rejection_reasons] == ["no_theme_match"]
    assert financials.calls == ["FAST"]
    assert ctx.run.status == RunStatus.COMPLETED


def test_an_early_stage_company_with_losses_is_scored_not_rejected() -> None:
    statements = {
        "EARLY": company_statements(
            "EARLY", as_of=AS_OF, growth=0.6, operating_margin=-0.3, fcf_margin=-0.25
        )
    }

    ctx = _run(["EARLY"], statements)

    early = ctx.candidates["EARLY"]
    assert early.status == CandidateStatus.SCORED
    assert early.metrics is not None and early.metrics.free_cash_flow < 0
    assert early.preferences["fcf_positive_or_improving"] is False
    assert early.screening_rank == 1


def test_short_history_is_rejected_at_screening() -> None:
    statements = {"NEW": FinancialStatements(symbol="NEW", annual=annual_periods([100, 150]))}

    ctx = _run(["NEW"], statements)

    new = ctx.candidates["NEW"]
    assert new.status == CandidateStatus.REJECTED
    assert new.stage == "screen_candidates"
    assert "insufficient_history" in [r.code for r in new.rejection_reasons]


def test_verification_failure_only_adds_a_note() -> None:
    ctx = _run(["FAST"], _statements(FAST=0.3), verifier=FakeFinancialDataProvider({}))

    fast = ctx.candidates["FAST"]
    assert fast.status == CandidateStatus.SCORED
    assert fast.notes == ["Verification failed: RuntimeError: no statements for FAST"]
    assert "verification_unavailable" in fast.metrics.flags
    assert ctx.run.status == RunStatus.COMPLETED


def test_matching_verification_figures_mark_periods_verified() -> None:
    statements = _statements(FAST=0.3)
    sec = FinancialStatements(
        symbol="FAST",
        annual=[
            make_period(p.period_end, provider="sec", revenue=str(p.revenue))
            for p in statements["FAST"].annual
        ],
    )

    ctx = _run(["FAST"], statements, verifier=FakeFinancialDataProvider({"FAST": sec}))

    financials = ctx.candidates["FAST"].financials
    assert all("sec_verified" in period.flags for period in financials.annual)


def test_batch_size_skips_the_smallest_eligible_companies() -> None:
    market = FakeMarketDataProvider({"BIG": 9e9, "MID": 8e9, "SMALL": 1e9})

    ctx = _run(
        ["BIG", "MID", "SMALL"],
        _statements(BIG=0.2, MID=0.2, SMALL=0.2),
        market=market,
        batch_size=2,
    )

    small = ctx.candidates["SMALL"]
    assert small.status == CandidateStatus.SKIPPED
    assert [r.code for r in small.rejection_reasons] == ["batch_limit"]
    assert ctx.candidates["BIG"].screening_rank is not None


def test_configured_symbols_join_their_theme_without_a_listing() -> None:
    seeded = Theme(
        name="robotics",
        industries=["Industrial - Machinery"],
        description_keywords=["nothing matches"],
        include_symbols=["SEED"],
    )

    ctx = _run([], _statements(SEED=0.3), themes=(seeded,))

    assert ctx.candidates["SEED"].themes == {"robotics": "configured symbol"}
    assert ctx.candidates["SEED"].status == CandidateStatus.SCORED


def test_a_failing_theme_query_is_an_issue_and_all_failing_fails_the_run() -> None:
    listings = [make_listing("FAST"), make_listing("APP", industry="Software - Application")]
    one_failing = FakeUniverseProvider(listings, failing_industries=("Software - Application",))

    ctx = _run([], _statements(FAST=0.3), universe=one_failing, themes=(ROBOTICS, SOFTWARE))

    assert ctx.run.status == RunStatus.PARTIAL
    assert any("Theme software discovery failed" in issue for issue in ctx.issues)

    all_failing = FakeUniverseProvider(
        listings, failing_industries=("Software - Application", "Industrial - Machinery")
    )
    repository = FakeDiscoveryRepository()
    failed = _run([], {}, universe=all_failing, themes=(ROBOTICS, SOFTWARE), repository=repository)

    assert failed.run.status == RunStatus.FAILED
    assert failed.run.summary["failed_step"] == "discover_companies"
    assert repository.runs[-1].status == RunStatus.FAILED


def test_a_persistence_failure_makes_the_run_partial() -> None:
    repository = FakeDiscoveryRepository(failing_symbols=("FAST",))

    ctx = _run(["FAST", "MID"], _statements(FAST=0.3, MID=0.2), repository=repository)

    assert ctx.run.status == RunStatus.PARTIAL
    assert [c.symbol for c in repository.candidates] == ["MID"]
    assert any("Could not persist FAST" in issue for issue in ctx.issues)


def test_repeated_runs_on_the_same_data_give_the_same_scores_and_ranks() -> None:
    symbols = ["A", "B", "C", "D", "E", "F"]
    growth = dict(zip(symbols, [0.05, 0.12, 0.18, 0.25, 0.33, 0.47], strict=True))

    def outcome() -> dict:
        ctx = _run(symbols, _statements(**growth))
        return {
            symbol: (c.screening_rank, c.growth_score.model_dump(), c.metrics.model_dump())
            for symbol, c in ctx.candidates.items()
        }

    first, second = outcome(), outcome()

    assert first == second
    assert first["F"][0] == 1
    # Six peers in one theme: percentiles are blended in.
    assert first["F"][1]["components"][0]["percentile"] is not None


def test_step_constructors_reject_invalid_configuration() -> None:
    with pytest.raises(ValueError, match="sum to 100"):
        ScoreCandidatesStep(
            weights={**WEIGHTS, "dilution": 50},
            percentile_weight=Decimal("0.4"),
            min_peer_group_size=5,
            min_coverage=Decimal("0.7"),
        )
    with pytest.raises(ValueError, match="unique"):
        DiscoverCompaniesStep(
            FakeUniverseProvider([]),
            [ROBOTICS, ROBOTICS],
            exchanges=EXCHANGES,
            min_market_cap=Decimal(0),
            max_companies_per_theme=5,
        )
    with pytest.raises(ValueError, match="annual_periods"):
        CollectFundamentalsStep(
            FakeFinancialDataProvider({}), None, annual_periods=2, quarterly_periods=8
        )
