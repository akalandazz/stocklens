"""Abstract interfaces for every external service the pipeline steps use.

Steps depend only on these classes. Each implementation inherits one of them, so a missing
method raises TypeError when the object is created rather than partway through a run.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from uuid import UUID

from research.models import (
    CollectedData,
    CompanyAnalysis,
    CompanyResult,
    CompanySnapshot,
    PipelineRun,
    PortfolioAssessment,
    PortfolioReport,
    ResearchBundle,
)


class DataCollector(ABC):
    """One data source. CollectDataStep runs every configured collector and merges results."""

    @abstractmethod
    def collect(self, ticker: str) -> CollectedData:
        """Return what this source has for ``ticker``. Report expected gaps (no results, an
        unreachable feed) in ``issues``; an exception counts as this source failing."""


class CompanyAnalyst(ABC):
    @abstractmethod
    def analyze(self, bundle: ResearchBundle) -> CompanyAnalysis:
        """Produce a sourced, qualitative analysis of one company. Leave ``sources`` empty:
        the pipeline validates the citations and attaches the source records."""


class PortfolioSynthesizer(ABC):
    @abstractmethod
    def synthesize(self, results: list[CompanyResult]) -> PortfolioAssessment:
        """Compare the companies; ``results`` includes failed ones so they can be named as
        limitations. Called only when at least one company completed. The pipeline builds
        the report around the returned assessment."""


class ResearchRepository(ABC):
    @abstractmethod
    def save_run(self, run: PipelineRun) -> None: ...

    @abstractmethod
    def save_snapshot(self, run_id: UUID, snapshot: CompanySnapshot) -> None: ...

    @abstractmethod
    def save_analysis(self, run_id: UUID, ticker: str, analysis: CompanyAnalysis) -> None: ...

    @abstractmethod
    def save_failure(self, run_id: UUID, ticker: str, error: str) -> None: ...

    @abstractmethod
    def save_report(self, report: PortfolioReport, html_path: str) -> None: ...


class ReportRenderer(ABC):
    @abstractmethod
    def render(self, report: PortfolioReport) -> str:
        """Write the report and return its path."""


class Notifier(ABC):
    @abstractmethod
    def send(self, report: PortfolioReport, html_path: str) -> None: ...
