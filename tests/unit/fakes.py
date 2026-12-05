"""Fake services for step and pipeline tests. Each one implements the real interface."""

from uuid import UUID

from interfaces import (
    CompanyAnalyst,
    DataCollector,
    Notifier,
    PortfolioSynthesizer,
    ReportRenderer,
    ResearchRepository,
)
from models import (
    CollectedData,
    CompanyAnalysis,
    CompanyResult,
    CompanySnapshot,
    PipelineRun,
    PortfolioReport,
    ResearchBundle,
    SourcedClaim,
    SourceReference,
)

SOURCE = SourceReference(
    id="facts", url="https://example.com", title="Company facts", source_type="provider"
)


class FakeSnapshotCollector(DataCollector):
    """Fails for FAIL; returns a snapshot without a statement date for UNDATED."""

    def collect(self, ticker: str) -> CollectedData:
        if ticker == "FAIL":
            raise RuntimeError("provider unavailable")
        extra = {"as_of": None} if ticker == "UNDATED" else {}
        return CollectedData(
            snapshot=CompanySnapshot(
                ticker=ticker, company_name="Robotics Co", sources=[SOURCE], **extra
            )
        )


class FakeCollector(DataCollector):
    """Returns fixed data for every ticker, or raises ``error``."""

    def __init__(self, data: CollectedData | None = None, error: Exception | None = None):
        self._data = data or CollectedData()
        self._error = error

    def collect(self, ticker: str) -> CollectedData:
        if self._error is not None:
            raise self._error
        return self._data.model_copy(deep=True)


class FakeAnalyst(CompanyAnalyst):
    """Fails for ANALYSIS_FAIL."""

    def analyze(self, bundle: ResearchBundle) -> CompanyAnalysis:
        if bundle.snapshot.ticker == "ANALYSIS_FAIL":
            raise RuntimeError("analyst unavailable")
        claim = [SourcedClaim(text="Robotics business.", source_ids=["facts"])]
        return CompanyAnalysis(
            ticker=bundle.snapshot.ticker,
            company_name=bundle.snapshot.company_name,
            business_model=claim,
            robotics_exposure=claim,
            competitive_advantages=claim,
            growth_catalysts=claim,
            risks=claim,
            recent_developments=claim,
            sources=[],
        )


class FakeSynthesizer(PortfolioSynthesizer):
    def __init__(self, claim_source: str = "facts", error: Exception | None = None) -> None:
        self.calls: list[list[CompanyResult]] = []
        self._claim_source = claim_source
        self._error = error

    def synthesize(
        self, run_id: UUID, results: list[CompanyResult], investment_horizon: str
    ) -> PortfolioReport:
        self.calls.append(list(results))
        if self._error is not None:
            raise self._error
        return PortfolioReport(
            run_id=run_id,
            investment_horizon=investment_horizon,
            companies=results,
            comparative_assessment=[
                SourcedClaim(text="Qualitative comparison.", source_ids=[self._claim_source])
            ],
            caveats=["Model caveat"],
        )


class FakeRepository(ResearchRepository):
    def __init__(self) -> None:
        self.runs: list[PipelineRun] = []
        self.snapshots: list[CompanySnapshot] = []
        self.analyses: list[tuple[str, CompanyAnalysis]] = []
        self.failures: list[tuple[str, str]] = []
        self.reports: list[tuple[PortfolioReport, str]] = []

    def save_run(self, run: PipelineRun) -> None:
        self.runs.append(run.model_copy(deep=True))

    def save_snapshot(self, run_id: UUID, snapshot: CompanySnapshot) -> None:
        self.snapshots.append(snapshot)

    def save_analysis(self, run_id: UUID, ticker: str, analysis: CompanyAnalysis) -> None:
        self.analyses.append((ticker, analysis))

    def save_failure(self, run_id: UUID, ticker: str, error: str) -> None:
        self.failures.append((ticker, error))

    def save_report(self, report: PortfolioReport, html_path: str) -> None:
        self.reports.append((report, html_path))


class FakeRenderer(ReportRenderer):
    def __init__(self, error: Exception | None = None) -> None:
        self._error = error

    def render(self, report: PortfolioReport) -> str:
        if self._error is not None:
            raise self._error
        return "/tmp/report.html"


class FakeNotifier(Notifier):
    def __init__(self, error: Exception | None = None) -> None:
        self.sent: list[str] = []
        self._error = error

    def send(self, report: PortfolioReport, html_path: str) -> None:
        if self._error is not None:
            raise self._error
        self.sent.append(html_path)
