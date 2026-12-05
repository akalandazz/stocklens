from decimal import Decimal

import pytest
from fakes import (
    FakeDiscoveryNotifier,
    FakeDiscoveryRepository,
    FakeNotifier,
    FakeUniverseProvider,
    make_listing,
)

from discovery.models import Theme
from discovery.pipeline import DiscoveryPipeline
from discovery.scoring import SCORING_VERSION
from discovery.steps.base import DiscoveryContext, DiscoveryStep
from discovery.steps.discover import DiscoverCompaniesStep
from discovery.steps.notify import NotifyDiscoveryStep
from discovery.steps.persist import PersistResultsStep
from models import RunStatus
from research.steps.notify import NotifyStep

ROBOTICS = Theme(name="robotics", industries=["Industrial - Machinery"])


class _FailingStep(DiscoveryStep):
    name = "failing"

    def run(self, ctx: DiscoveryContext) -> None:
        raise RuntimeError("provider down")


class _OptionalFailingStep(_FailingStep):
    name = "optional_failing"
    critical = False


def _pipeline(
    symbols: list[str],
    repository: FakeDiscoveryRepository,
    *extra: DiscoveryStep,
) -> DiscoveryPipeline:
    steps: list[DiscoveryStep] = [
        DiscoverCompaniesStep(
            FakeUniverseProvider([make_listing(symbol) for symbol in symbols]),
            [ROBOTICS],
            exchanges=["NASDAQ"],
            min_market_cap=Decimal(0),
            max_companies_per_theme=10,
        ),
        *extra,
        PersistResultsStep(repository),
    ]
    return DiscoveryPipeline(steps, repository, run_config={"test": True})


def test_a_discovered_and_persisted_universe_is_completed() -> None:
    repository = FakeDiscoveryRepository()

    ctx = _pipeline(["FAST"], repository).run()

    assert ctx.run.status == RunStatus.COMPLETED
    assert repository.runs[0].status == RunStatus.RUNNING
    assert repository.runs[-1].summary["discovered"] == 1
    assert ctx.run.scoring_version == SCORING_VERSION


def test_an_empty_universe_fails_the_run() -> None:
    ctx = _pipeline([], FakeDiscoveryRepository()).run()

    assert ctx.run.status == RunStatus.FAILED
    assert ctx.candidates == {}


def test_critical_step_failure_stops_the_run() -> None:
    repository = FakeDiscoveryRepository()

    ctx = _pipeline(["FAST"], repository, _FailingStep()).run()

    assert ctx.run.status == RunStatus.FAILED
    assert ctx.run.summary["failed_step"] == "failing"
    assert repository.candidates == []
    assert any("provider down" in issue for issue in ctx.issues)


def test_optional_step_failure_makes_the_run_partial() -> None:
    repository = FakeDiscoveryRepository()

    ctx = _pipeline(["FAST"], repository, _OptionalFailingStep()).run()

    assert ctx.run.status == RunStatus.PARTIAL
    assert ctx.run.summary["failed_step"] is None
    assert [c.symbol for c in repository.candidates] == ["FAST"]


def test_a_failing_notifier_makes_the_run_partial_after_candidates_are_saved() -> None:
    repository = FakeDiscoveryRepository()
    notifier = FakeDiscoveryNotifier(RuntimeError("telegram down"))
    steps: list[DiscoveryStep] = [
        DiscoverCompaniesStep(
            FakeUniverseProvider([make_listing("FAST")]),
            [ROBOTICS],
            exchanges=["NASDAQ"],
            min_market_cap=Decimal(0),
            max_companies_per_theme=10,
        ),
        PersistResultsStep(repository),
        NotifyDiscoveryStep(notifier, top_n=5),
    ]

    ctx = DiscoveryPipeline(steps, repository, run_config={}).run()

    assert ctx.run.status == RunStatus.PARTIAL
    assert [c.symbol for c in repository.candidates] == ["FAST"]
    assert any("notify" in issue and "telegram down" in issue for issue in ctx.issues)


def test_a_step_without_a_name_is_rejected_at_definition() -> None:
    with pytest.raises(TypeError, match="non-empty class attribute 'name'"):

        class Nameless(DiscoveryStep):
            def run(self, ctx: DiscoveryContext) -> None: ...


def test_the_pipeline_only_accepts_discovery_steps() -> None:
    with pytest.raises(TypeError, match="is not a DiscoveryStep"):
        DiscoveryPipeline([object()], FakeDiscoveryRepository(), run_config={})
    with pytest.raises(TypeError, match="NotifyStep is not a DiscoveryStep"):
        DiscoveryPipeline([NotifyStep(FakeNotifier())], FakeDiscoveryRepository(), run_config={})
