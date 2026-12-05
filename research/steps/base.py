"""The Step contract. Every pipeline step subclasses ``Step`` and follows these rules.

1. Steps share data only through ``RunContext``. A step reads the fields earlier steps
   filled in and writes its own; it never calls another step.
2. The constructor takes service interfaces and plain values only: no Settings object,
   no concrete adapters, and no I/O.
3. A failure for one company is data, not an exception: record a failed ``CompanyResult``
   and continue with the next ticker.
4. An exception that escapes ``run`` stops the pipeline and fails the run if the step is
   ``critical``. Otherwise the pipeline logs it, adds it to ``ctx.issues`` and continues.
5. Steps are synchronous: no threads, sleeps or retries.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import ClassVar

from research.models import CompanyResult, PipelineRun, PortfolioReport, ResearchBundle


@dataclass
class RunContext:
    """Everything one run produces, filled in step by step."""

    run: PipelineRun
    tickers: list[str]
    bundles: dict[str, ResearchBundle] = field(default_factory=dict)
    results: dict[str, CompanyResult] = field(default_factory=dict)
    report: PortfolioReport | None = None
    report_path: str | None = None
    issues: list[str] = field(default_factory=list)

    def ordered_results(self) -> list[CompanyResult]:
        """Company results in the configured ticker order."""
        return [self.results[ticker] for ticker in self.tickers if ticker in self.results]


class Step(ABC):
    """One stage of the pipeline. See the module docstring for the rules."""

    name: ClassVar[str]
    critical: ClassVar[bool] = True

    def __init_subclass__(cls, **kwargs) -> None:
        super().__init_subclass__(**kwargs)
        if not getattr(cls, "name", ""):
            raise TypeError(f"{cls.__name__} must set a non-empty class attribute 'name'")

    @abstractmethod
    def run(self, ctx: RunContext) -> None: ...
