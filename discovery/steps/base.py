"""The discovery step base and context. The step rules live in ``core/pipeline.py``."""

from __future__ import annotations

from abc import ABC
from dataclasses import dataclass, field

from core.pipeline import Step
from discovery.models import Candidate, DiscoveryRun


@dataclass
class DiscoveryContext:
    """Everything one discovery run produces, filled in step by step."""

    run: DiscoveryRun
    candidates: dict[str, Candidate] = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)

    def active_candidates(self) -> list[Candidate]:
        """Candidates still in the run, in symbol order so every run processes them alike."""
        return [self.candidates[s] for s in sorted(self.candidates) if self.candidates[s].active]


class DiscoveryStep(Step[DiscoveryContext], ABC):
    """One stage of the discovery pipeline. See ``core/pipeline.py`` for the rules."""
