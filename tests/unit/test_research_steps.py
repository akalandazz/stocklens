import pytest
from fakes import (
    SOURCE,
    FakeAnalyst,
    FakeCollector,
    FakeNotifier,
    FakeRenderer,
    FakeResearchRepository,
    FakeSnapshotCollector,
    FakeSynthesizer,
)

from research.models import CollectedData, CompanyResult, NewsItem, ResearchRun
from research.steps.analyze import AnalyzeCompaniesStep
from research.steps.base import ResearchContext
from research.steps.collect import CollectDataStep
from research.steps.notify import NotifyStep
from research.steps.report import RenderReportStep
from research.steps.synthesize import SynthesizePortfolioStep


def _ctx(*tickers: str) -> ResearchContext:
    return ResearchContext(run=ResearchRun(), tickers=list(tickers))


def _collect(ctx: ResearchContext, repository: FakeResearchRepository) -> None:
    thresholds = {"stale_data_hours": 4320, "market_data_stale_hours": 72}
    CollectDataStep([FakeSnapshotCollector()], repository, **thresholds).run(ctx)


def _collected_and_analyzed(*tickers: str) -> ResearchContext:
    repository = FakeResearchRepository()
    ctx = _ctx(*tickers)
    _collect(ctx, repository)
    AnalyzeCompaniesStep(FakeAnalyst(), repository).run(ctx)
    return ctx


def test_collect_records_failures_and_keeps_going() -> None:
    repository = FakeResearchRepository()
    ctx = _ctx("FAIL", "OK")

    _collect(ctx, repository)

    assert list(ctx.bundles) == ["OK"]
    assert ctx.results["FAIL"].status == "failed"
    assert "provider unavailable" in ctx.results["FAIL"].error
    assert repository.failures[0][0] == "FAIL"
    assert [snapshot.ticker for snapshot in repository.snapshots] == ["OK"]


def test_collect_treats_undated_snapshot_as_stale() -> None:
    ctx = _ctx("UNDATED")

    _collect(ctx, FakeResearchRepository())

    bundle = ctx.bundles["UNDATED"]
    assert bundle.snapshot.stale is True
    assert any("period date unavailable" in issue for issue in bundle.collection_issues)


def test_analyze_adds_collection_issues_as_limitations() -> None:
    ctx = _collected_and_analyzed("UNDATED", "FAIL")

    result = ctx.results["UNDATED"]
    assert result.status == "completed"
    assert any("period date unavailable" in item for item in result.analysis.limitations)
    assert [source.id for source in result.analysis.sources] == ["facts"]
    assert ctx.results["FAIL"].status == "failed"


def test_analyze_failure_keeps_the_snapshot() -> None:
    ctx = _collected_and_analyzed("ANALYSIS_FAIL")

    result = ctx.results["ANALYSIS_FAIL"]
    assert result.status == "failed"
    assert result.snapshot is not None


def test_synthesize_skips_the_model_when_nothing_completed() -> None:
    ctx = _ctx("FAIL")
    ctx.results["FAIL"] = CompanyResult(ticker="FAIL", status="failed", error="boom")
    synthesizer = FakeSynthesizer()

    SynthesizePortfolioStep(synthesizer, investment_horizon="1-3").run(ctx)

    assert synthesizer.calls == []
    assert any("No company analysis" in caveat for caveat in ctx.report.caveats)
    assert any("FAIL" in caveat for caveat in ctx.report.caveats)


def test_synthesize_merges_model_and_failure_caveats() -> None:
    ctx = _collected_and_analyzed("OK", "FAIL")

    SynthesizePortfolioStep(FakeSynthesizer(), investment_horizon="1-3").run(ctx)

    assert ctx.report.comparative_assessment[0].source_ids == ["facts"]
    assert ctx.report.caveats[0] == "Model caveat"
    assert any("FAIL" in caveat for caveat in ctx.report.caveats)
    assert ctx.issues == []


@pytest.mark.parametrize(
    "synthesizer",
    [FakeSynthesizer(claim_source="invented"), FakeSynthesizer(error=RuntimeError("down"))],
    ids=["unknown-citation", "model-error"],
)
def test_synthesize_falls_back_to_report_without_comparison(synthesizer) -> None:
    ctx = _collected_and_analyzed("OK")

    SynthesizePortfolioStep(synthesizer, investment_horizon="1-3").run(ctx)

    assert ctx.report.comparative_assessment == []
    assert any("synthesis unavailable" in caveat for caveat in ctx.report.caveats)
    assert len(ctx.issues) == 1


def test_report_renders_and_saves() -> None:
    repository = FakeResearchRepository()
    ctx = _collected_and_analyzed("OK")
    SynthesizePortfolioStep(FakeSynthesizer(), investment_horizon="1-3").run(ctx)

    RenderReportStep(FakeRenderer(), repository).run(ctx)

    assert ctx.report_path == "/tmp/report.html"
    assert repository.reports == [(ctx.report, "/tmp/report.html")]


def test_report_without_a_report_raises() -> None:
    with pytest.raises(RuntimeError, match="No portfolio report"):
        RenderReportStep(FakeRenderer(), FakeResearchRepository()).run(_ctx("OK"))


def test_notify_is_optional_and_sends_the_path() -> None:
    notifier = FakeNotifier()
    ctx = _collected_and_analyzed("OK")
    SynthesizePortfolioStep(FakeSynthesizer(), investment_horizon="1-3").run(ctx)
    RenderReportStep(FakeRenderer(), FakeResearchRepository()).run(ctx)

    NotifyStep(notifier).run(ctx)

    assert NotifyStep.critical is False
    assert notifier.sent == ["/tmp/report.html"]


def _collect_with(collectors, *tickers: str) -> ResearchContext:
    ctx = _ctx(*tickers)
    thresholds = {"stale_data_hours": 4320, "market_data_stale_hours": 72}
    CollectDataStep(collectors, FakeResearchRepository(), **thresholds).run(ctx)
    return ctx


def test_collect_merges_every_collector_in_order() -> None:
    news = NewsItem(title="OK news", summary="", url="https://news.example/a", source_id="n1")
    collectors = [
        FakeSnapshotCollector(),
        FakeCollector(CollectedData(news=[news], issues=["first issue"])),
        FakeCollector(CollectedData(filings=[SOURCE], issues=["second issue"])),
    ]

    ctx = _collect_with(collectors, "OK")

    bundle = ctx.bundles["OK"]
    assert bundle.snapshot.ticker == "OK"
    assert [item.source_id for item in bundle.news] == ["n1"]
    assert [filing.id for filing in bundle.filings] == ["facts"]
    assert bundle.collection_issues[:2] == ["first issue", "second issue"]


def test_failing_collector_becomes_an_issue_not_a_failed_company() -> None:
    collectors = [FakeSnapshotCollector(), FakeCollector(error=RuntimeError("feed parser bug"))]

    ctx = _collect_with(collectors, "OK")

    assert "OK" not in ctx.results
    issues = ctx.bundles["OK"].collection_issues
    assert any("FakeCollector" in issue and "feed parser bug" in issue for issue in issues)


def test_ticker_fails_when_no_collector_returns_a_snapshot() -> None:
    ctx = _collect_with([FakeCollector(CollectedData(issues=["news only"]))], "OK")

    assert ctx.bundles == {}
    assert ctx.results["OK"].status == "failed"
    assert "No financial snapshot" in ctx.results["OK"].error


def test_snapshot_collector_error_is_kept_in_the_failure() -> None:
    ctx = _collect_with([FakeSnapshotCollector(), FakeCollector()], "FAIL")

    assert "provider unavailable" in ctx.results["FAIL"].error


def test_collect_needs_at_least_one_collector() -> None:
    with pytest.raises(ValueError, match="at least one collector"):
        CollectDataStep([], FakeResearchRepository(), stale_data_hours=1, market_data_stale_hours=1)


def test_step_constructors_reject_invalid_configuration() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        CollectDataStep(
            [FakeSnapshotCollector()],
            FakeResearchRepository(),
            stale_data_hours=0,
            market_data_stale_hours=72,
        )
    with pytest.raises(ValueError, match="investment_horizon"):
        SynthesizePortfolioStep(FakeSynthesizer(), investment_horizon=" ")
