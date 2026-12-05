"""The discovery step contract. The rules match the research pipeline's (``steps/base.py``),
but discovery has its own context and base class so the two pipelines share nothing.

1. Steps share data only through ``DiscoveryContext``; a step never calls another step.
2. The constructor takes ports and plain values only (no Settings, no concrete adapters, no
   I/O) and validates them.
3. A failure for one symbol is data, not an exception: ``record_candidate_failure`` and continue.
4. An exception that escapes ``run`` fails the run if the step is ``critical``; otherwise it is
   added to ``ctx.issues``.
5. Steps are synchronous: no threads, sleeps or retries.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import ClassVar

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


class DiscoveryStep(ABC):
    name: ClassVar[str]
    critical: ClassVar[bool] = True

    def __init_subclass__(cls, **kwargs) -> None:
        super().__init_subclass__(**kwargs)
        if not getattr(cls, "name", ""):
            raise TypeError(f"{cls.__name__} must set a non-empty class attribute 'name'")

    @abstractmethod
    def run(self, ctx: DiscoveryContext) -> None: ...
