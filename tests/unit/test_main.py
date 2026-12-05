import pytest
from fakes import FakeRepository

from config import Settings
from main import build_pipeline


@pytest.fixture(autouse=True)
def _clear_env(monkeypatch) -> None:
    for name in ("ANALYSIS_PROVIDER", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.delenv(name, raising=False)


def _step_names(**settings) -> list[str]:
    pipeline = build_pipeline(Settings(_env_file=None, **settings), FakeRepository())
    return [step.name for step in pipeline._steps]


def test_pipeline_runs_the_steps_in_order() -> None:
    assert _step_names() == ["collect", "analyze", "synthesize", "report"]


def test_notify_step_is_added_only_when_telegram_is_configured() -> None:
    names = _step_names(telegram_bot_token="token", telegram_chat_id="chat")
    assert names[-1] == "notify"
