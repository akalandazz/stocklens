"""The research step base and context. The step rules live in ``core/pipeline.py``."""

from __future__ import annotations

from abc import ABC
from dataclasses import dataclass, field

from core.pipeline import Step
from research.models import CompanyResult, PortfolioReport, ResearchBundle, ResearchRun


@dataclass
class ResearchContext:
    """Everything one research run produces, filled in step by step."""

    run: ResearchRun
    tickers: list[str]
    bundles: dict[str, ResearchBundle] = field(default_factory=dict)
    results: dict[str, CompanyResult] = field(default_factory=dict)
    report: PortfolioReport | None = None
    report_path: str | None = None
    issues: list[str] = field(default_factory=list)

    def ordered_results(self) -> list[CompanyResult]:
        """Company results in the configured ticker order."""
        return [self.results[ticker] for ticker in self.tickers if ticker in self.results]


class ResearchStep(Step[ResearchContext], ABC):
    """One stage of the research pipeline. See ``core/pipeline.py`` for the rules."""
