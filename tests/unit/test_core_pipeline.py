from abc import ABC
from dataclasses import dataclass, field
from uuid import UUID, uuid4

import pytest

from core.pipeline import Step, decide_status, run_steps, validate_steps
from models import RunStatus


@dataclass
class _Run:
    id: UUID = field(default_factory=uuid4)


@dataclass
class _Context:
    run: _Run = field(default_factory=_Run)
    issues: list[str] = field(default_factory=list)
    ran: list[str] = field(default_factory=list)


class _TestStep(Step[_Context], ABC):
    """An abstract run-type base, like ResearchStep and DiscoveryStep."""


class _First(_TestStep):
    name = "first"

    def run(self, ctx: _Context) -> None:
        ctx.ran.append(self.name)


class _Broken(_TestStep):
    name = "broken"

    def run(self, ctx: _Context) -> None:
        ctx.ran.append(self.name)
        raise RuntimeError("disk full")


class _OptionalBroken(_Broken):
    name = "optional"
    critical = False


class _Last(_First):
    name = "last"


def test_steps_run_in_order_and_nothing_failed() -> None:
    ctx = _Context()

    assert run_steps([_First(), _Last()], ctx, pipeline="test") is None
    assert ctx.ran == ["first", "last"]
    assert ctx.issues == []


def test_a_critical_failure_stops_the_steps_and_names_the_step() -> None:
    ctx = _Context()

    failed = run_steps([_First(), _Broken(), _Last()], ctx, pipeline="test")

    assert failed == "broken"
    assert ctx.ran == ["first", "broken"]
    assert ctx.issues == ["Step broken failed: RuntimeError: disk full"]


def test_an_optional_failure_is_an_issue_and_the_steps_continue() -> None:
    ctx = _Context()

    failed = run_steps([_OptionalBroken(), _Last()], ctx, pipeline="test")

    assert failed is None
    assert ctx.ran == ["optional", "last"]
    assert ctx.issues == ["Optional step optional failed: RuntimeError: disk full"]


@pytest.mark.parametrize(
    ("failed_step", "succeeded", "failed", "issues", "expected"),
    [
        (None, True, False, [], RunStatus.COMPLETED),
        (None, True, True, [], RunStatus.PARTIAL),
        (None, True, False, ["an issue"], RunStatus.PARTIAL),
        (None, False, False, [], RunStatus.FAILED),
        ("report", True, False, [], RunStatus.FAILED),
    ],
)
def test_the_run_status_rule(failed_step, succeeded, failed, issues, expected) -> None:
    status = decide_status(
        failed_step=failed_step, succeeded=succeeded, failed=failed, issues=issues
    )

    assert status == expected


def test_an_abstract_run_type_base_needs_no_name_but_a_concrete_step_does() -> None:
    class AnotherBase(Step[_Context], ABC):
        pass

    with pytest.raises(TypeError, match="non-empty class attribute 'name'"):

        class Nameless(AnotherBase):
            def run(self, ctx: _Context) -> None: ...


def test_validate_steps_accepts_only_the_given_step_type() -> None:
    class OtherBase(Step[_Context], ABC):
        pass

    class Other(OtherBase):
        name = "other"

        def run(self, ctx: _Context) -> None: ...

    assert [step.name for step in validate_steps([_First()], _TestStep)] == ["first"]
    with pytest.raises(TypeError, match="Other is not a _TestStep"):
        validate_steps([_First(), Other()], _TestStep)
