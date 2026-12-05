"""Abstract interfaces for every external service the pipeline steps use.

Steps depend only on these classes. Each implementation inherits one of them, so a missing
method raises TypeError when the object is created rather than partway through a run.
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from typing import Any, ClassVar
from uuid import UUID

from research.models import (
    CollectedData,
    CompanyAnalysis,
    CompanyResult,
    CompanySnapshot,
    PortfolioAssessment,
    PortfolioReport,
    ResearchBundle,
    ResearchRun,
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
    def save_run(self, run: ResearchRun) -> None: ...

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


class LLMResponseError(RuntimeError):
    """The model returned no usable structured result (refusal, truncation, bad JSON)."""


class LLMClient(ABC):
    """One LLM provider. ``LLMAnalyst`` builds the prompts and schemas; a client only sends them
    and returns the structured answer."""

    provider: ClassVar[str]
    model: str

    @abstractmethod
    def complete_json(
        self, system: str, prompt: str, schema: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Return the model's answer as a JSON object matching ``schema``, plus call
        statistics (token counts, stop reason, ...) for logging."""

    @staticmethod
    def parse_json_object(text: str) -> dict[str, Any]:
        if not text.strip():
            raise LLMResponseError("Response contained no structured result")
        try:
            result = json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMResponseError("Structured result was not valid JSON") from exc
        if not isinstance(result, dict):
            raise LLMResponseError("Structured result was not a JSON object")
        return result
