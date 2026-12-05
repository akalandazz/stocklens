from __future__ import annotations

from research.interfaces import Notifier
from research.steps.base import ResearchContext, ResearchStep


class NotifyStep(ResearchStep):
    """Send the rendered report. Optional: a failure here does not fail the run."""

    name = "notify"
    critical = False

    def __init__(self, notifier: Notifier) -> None:
        self._notifier = notifier

    def run(self, ctx: ResearchContext) -> None:
        if ctx.report is None or ctx.report_path is None:
            raise RuntimeError("No rendered report to send")
        self._notifier.send(ctx.report, ctx.report_path)
