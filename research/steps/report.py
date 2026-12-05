from __future__ import annotations

from research.interfaces import ReportRenderer, ResearchRepository
from research.steps.base import ResearchContext, ResearchStep


class RenderReportStep(ResearchStep):
    """Render ``ctx.report`` and save it; writes ``ctx.report_path``."""

    name = "report"

    def __init__(self, renderer: ReportRenderer, repository: ResearchRepository) -> None:
        self._renderer = renderer
        self._repository = repository

    def run(self, ctx: ResearchContext) -> None:
        if ctx.report is None:
            raise RuntimeError("No portfolio report was produced")
        ctx.report_path = self._renderer.render(ctx.report)
        self._repository.save_report(ctx.report, ctx.report_path)
