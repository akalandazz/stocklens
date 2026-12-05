import pytest
from fakes import (
    FakeAnalyst,
    FakeNotifier,
    FakeRenderer,
    FakeRepository,
    FakeSnapshotCollector,
    FakeSynthesizer,
)

from research.pipeline import Pipeline
from research.steps.analyze import AnalyzeCompaniesStep
from research.steps.base import RunContext, Step
from research.steps.collect import CollectDataStep
from research.steps.notify import NotifyStep
from research.steps.report import RenderReportStep
from research.steps.synthesize import SynthesizePortfolioStep


def _pipeline(
    repository: FakeRepository,
    synthesizer: FakeSynthesizer | None = None,
    renderer: FakeRenderer | None = None,
    notifier: FakeNotifier | None = None,
) -> Pipeline:
    steps: list[Step] = [
        CollectDataStep(
            [FakeSnapshotCollector()], repository, stale_data_hours=4320, market_data_stale_hours=72
        ),
        AnalyzeCompaniesStep(FakeAnalyst(), repository),
        SynthesizePortfolioStep(synthesizer or FakeSynthesizer(), "1-3"),
        RenderReportStep(renderer or FakeRenderer(), repository),
    ]
    if notifier is not None:
        steps.append(NotifyStep(notifier))
    return Pipeline(steps, repository)


def test_company_failures_do_not_block_the_report() -> None:
    repository = FakeRepository()
    synthesizer = FakeSynthesizer()

    ctx = _pipeline(repository, synthesizer).run(["OK", "FAIL", "ANALYSIS_FAIL"])

    assert ctx.report_path == "/tmp/report.html"
    (results,) = synthesizer.calls
    assert [r.ticker for r in results] == ["OK", "FAIL", "ANALYSIS_FAIL"]
    assert [r.status for r in results] == ["completed", "failed", "failed"]
    assert results[1].snapshot is None
    assert results[2].snapshot is not None
    assert [ticker for ticker, _ in repository.analyses] == ["OK"]
    assert len(repository.reports) == 1
    final = repository.runs[-1]
    assert final.status.value == "partial"
    assert final.summary["completed"] == 1
    assert final.summary["failed_tickers"] == ["FAIL", "ANALYSIS_FAIL"]
    assert final.summary["failed_step"] is None


def test_all_companies_completed_is_completed() -> None:
    repository = FakeRepository()
    notifier = FakeNotifier()

    ctx = _pipeline(repository, notifier=notifier).run(["OK"])

    assert ctx.run.status.value == "completed"
    assert notifier.sent == ["/tmp/report.html"]
    assert repository.runs[0].status.value == "running"


def test_run_with_no_completed_companies_is_failed_but_still_reported() -> None:
    repository = FakeRepository()
    synthesizer = FakeSynthesizer()

    ctx = _pipeline(repository, synthesizer).run(["FAIL", "ANALYSIS_FAIL"])

    assert ctx.run.status.value == "failed"
    assert synthesizer.calls == []
    assert len(repository.reports) == 1


def test_critical_step_failure_stops_the_run() -> None:
    repository = FakeRepository()
    notifier = FakeNotifier()

    pipeline = _pipeline(repository, renderer=FakeRenderer(OSError("disk full")), notifier=notifier)

    ctx = pipeline.run(["OK"])

    assert ctx.run.status.value == "failed"
    assert ctx.run.summary["failed_step"] == "report"
    assert notifier.sent == []
    assert any("disk full" in issue for issue in ctx.issues)


def test_optional_step_failure_makes_the_run_partial() -> None:
    repository = FakeRepository()

    ctx = _pipeline(repository, notifier=FakeNotifier(RuntimeError("telegram down"))).run(["OK"])

    assert ctx.run.status.value == "partial"
    assert ctx.run.summary["failed_step"] is None
    assert any("notify" in issue for issue in ctx.issues)


def test_step_without_a_name_is_rejected_at_definition() -> None:
    with pytest.raises(TypeError, match="name"):

        class Nameless(Step):
            def run(self, ctx: RunContext) -> None: ...


def test_step_without_run_cannot_be_created() -> None:
    class Incomplete(Step):
        name = "incomplete"

    with pytest.raises(TypeError):
        Incomplete()


def test_pipeline_rejects_objects_that_are_not_steps() -> None:
    class LooksLikeAStep:
        name = "fake"

        def run(self, ctx: RunContext) -> None: ...

    with pytest.raises(TypeError, match="not a Step"):
        Pipeline([LooksLikeAStep()], FakeRepository())
