"""The step contract and step runner shared by both run types (research and discovery).

Each run type defines its own context (``ResearchContext``, ``DiscoveryContext``), a one-line
step base (``ResearchStep``, ``DiscoveryStep``) and a pipeline class that decides what its run
summary holds. Running steps and turning the outcome into a ``RunStatus`` happen only here, so
both pipelines follow the same rules:

1. Steps share data only through their context. A step reads the fields earlier steps filled in
   and writes its own; it never calls another step.
2. The constructor takes ports and plain values only (no Settings object, no concrete adapters,
   no I/O) and validates them.
3. A failure for one company is data, not an exception: the run type's ``record_*_failure``
   helper records it and the step continues with the next company.
4. An exception that escapes ``run`` stops the pipeline and fails the run if the step is
   ``critical``. Otherwise it is logged, added to ``ctx.issues`` and the run continues.
5. Steps are synchronous: no threads, sleeps or retries.
"""

from __future__ import annotations

import inspect
import logging
import time
from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import ClassVar, Generic, Protocol, TypeVar
from uuid import UUID

from models import RunStatus

logger = logging.getLogger(__name__)


class _Run(Protocol):
    @property
    def id(self) -> UUID: ...


class StepContext(Protocol):
    """What the runner needs from a run type's context."""

    @property
    def run(self) -> _Run: ...

    @property
    def issues(self) -> list[str]: ...


C = TypeVar("C", bound=StepContext)


class Step(ABC, Generic[C]):
    """One stage of a pipeline. See the module docstring for the rules."""

    name: ClassVar[str]
    critical: ClassVar[bool] = True

    def __init_subclass__(cls, **kwargs) -> None:
        super().__init_subclass__(**kwargs)
        # Abstract bases (ResearchStep, DiscoveryStep) have no name; every concrete step must.
        if not inspect.isabstract(cls) and not getattr(cls, "name", ""):
            raise TypeError(f"{cls.__name__} must set a non-empty class attribute 'name'")

    @abstractmethod
    def run(self, ctx: C) -> None: ...


S = TypeVar("S", bound=Step)


def validate_steps(steps: Sequence[object], step_type: type[S]) -> list[S]:
    """The steps as a list; a pipeline accepts only its own run type's steps."""
    checked: list[S] = []
    for step in steps:
        if not isinstance(step, step_type):
            raise TypeError(f"{type(step).__name__} is not a {step_type.__name__}")
        checked.append(step)
    return checked


def run_steps(steps: Sequence[Step[C]], ctx: C, *, pipeline: str) -> str | None:
    """Run the steps in order; return the name of the critical step that failed, if any."""
    for step in steps:
        if not _run_step(step, ctx, pipeline):
            return step.name
    return None


def _run_step(step: Step[C], ctx: C, pipeline: str) -> bool:
    """Run one step; return False when a critical step failed."""
    context = {"pipeline": pipeline, "step": step.name, "run_id": str(ctx.run.id)}
    logger.info("Step started", extra=context)
    started = time.perf_counter()
    try:
        step.run(ctx)
    except Exception as exc:
        logger.exception("Step failed", extra=context)
        if step.critical:
            ctx.issues.append(f"Step {step.name} failed: {type(exc).__name__}: {exc}")
            return False
        ctx.issues.append(f"Optional step {step.name} failed: {type(exc).__name__}: {exc}")
        return True
    logger.info(
        "Step finished",
        extra={**context, "duration_s": round(time.perf_counter() - started, 1)},
    )
    return True


def decide_status(
    *, failed_step: str | None, succeeded: bool, failed: bool, issues: list[str]
) -> RunStatus:
    """The run status rule both pipelines share.

    FAILED if a critical step failed or nothing succeeded; PARTIAL if a company failed or the
    run has issues; otherwise COMPLETED. Each pipeline decides what ``succeeded`` and
    ``failed`` mean for its own results.
    """
    if failed_step is not None or not succeeded:
        return RunStatus.FAILED
    if failed or issues:
        return RunStatus.PARTIAL
    return RunStatus.COMPLETED
