import pytest
from fakes import FakeDiscoveryRepository, FakeResearchRepository

from config import Settings
from main import build_discovery_pipeline, build_research_pipeline, main

THEMES = [{"name": "robotics", "industries": ["Industrial - Machinery"]}]
SEC_AGENT = "StockLens research team@stocklens.test"


@pytest.fixture(autouse=True)
def _clear_env(monkeypatch) -> None:
    for name in (
        "ANALYSIS_PROVIDER",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
        "FMP_API_KEY",
        "SEC_USER_AGENT",
        "DISCOVERY_VERIFICATION_PROVIDER",
    ):
        monkeypatch.delenv(name, raising=False)


def _step_names(**settings) -> list[str]:
    pipeline = build_research_pipeline(
        Settings(_env_file=None, **settings), FakeResearchRepository()
    )
    return [step.name for step in pipeline._steps]


def _discovery_settings(**values) -> Settings:
    defaults = {
        "fmp_api_key": "key",
        "discovery_themes": THEMES,
        "sec_user_agent": SEC_AGENT,
    }
    return Settings(_env_file=None, **(defaults | values))


def test_pipeline_runs_the_steps_in_order() -> None:
    assert _step_names() == ["collect", "analyze", "synthesize", "report"]


def test_research_needs_at_least_one_ticker() -> None:
    settings = Settings(_env_file=None, tickers=" , ")

    with pytest.raises(ValueError, match="at least one ticker"):
        build_research_pipeline(settings, FakeResearchRepository())


def test_notify_step_is_added_only_when_telegram_is_configured() -> None:
    names = _step_names(telegram_bot_token="token", telegram_chat_id="chat")
    assert names[-1] == "notify"


def test_discovery_pipeline_runs_its_nine_steps_in_order() -> None:
    pipeline = build_discovery_pipeline(_discovery_settings(), FakeDiscoveryRepository())

    assert [step.name for step in pipeline._steps] == [
        "discover_companies",
        "filter_universe",
        "collect_fundamentals",
        "normalize_financials",
        "calculate_growth_metrics",
        "screen_candidates",
        "score_candidates",
        "rank_candidates",
        "persist_results",
    ]


def test_discovery_notify_step_is_added_last_only_when_telegram_is_configured() -> None:
    settings = _discovery_settings(telegram_bot_token="token", telegram_chat_id="chat")
    pipeline = build_discovery_pipeline(settings, FakeDiscoveryRepository())

    assert [step.name for step in pipeline._steps][-2:] == ["persist_results", "notify"]


def test_the_notify_setting_is_not_part_of_the_discovery_run_config() -> None:
    def run_config(top_n: int) -> dict:
        settings = _discovery_settings(discovery_notify_top_n=top_n)
        return build_discovery_pipeline(settings, FakeDiscoveryRepository())._run_config

    assert run_config(5) == run_config(20)


def test_discovery_needs_an_fmp_api_key() -> None:
    with pytest.raises(ValueError, match="FMP_API_KEY"):
        build_discovery_pipeline(_discovery_settings(fmp_api_key=None), FakeDiscoveryRepository())


def test_discovery_needs_at_least_one_theme() -> None:
    with pytest.raises(ValueError, match="at least one theme"):
        build_discovery_pipeline(
            _discovery_settings(discovery_themes=[]), FakeDiscoveryRepository()
        )


def test_sec_verification_refuses_the_placeholder_user_agent() -> None:
    settings = _discovery_settings(sec_user_agent="StockLens admin@example.com")

    with pytest.raises(ValueError, match="SEC_USER_AGENT"):
        build_discovery_pipeline(settings, FakeDiscoveryRepository())


def test_discovery_without_verification_needs_no_sec_user_agent() -> None:
    settings = _discovery_settings(
        sec_user_agent="StockLens admin@example.com", discovery_verification_provider="none"
    )

    assert build_discovery_pipeline(settings, FakeDiscoveryRepository())


def test_an_unknown_command_is_rejected() -> None:
    with pytest.raises(SystemExit):
        main(["bogus"])


def test_no_command_runs_discovery(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr("main.Settings", lambda: _discovery_settings())
    monkeypatch.setattr("main.run_discovery", lambda settings: calls.append("discover") or 0)
    monkeypatch.setattr("main.run_research", lambda settings: calls.append("research") or 0)

    assert main([]) == 0
    assert calls == ["discover"]


def test_research_command_runs_research(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr("main.Settings", lambda: _discovery_settings())
    monkeypatch.setattr("main.run_discovery", lambda settings: calls.append("discover") or 0)
    monkeypatch.setattr("main.run_research", lambda settings: calls.append("research") or 0)

    assert main(["research"]) == 0
    assert calls == ["research"]
