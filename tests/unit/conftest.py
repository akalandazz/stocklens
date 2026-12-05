import pytest

from config import CONFIG_PATH_ENV


@pytest.fixture(autouse=True)
def _no_local_config_file(monkeypatch, tmp_path) -> None:
    """Keep a developer's config.yml out of unit tests: point at a file that does not exist."""
    monkeypatch.setenv(CONFIG_PATH_ENV, str(tmp_path / "absent.yml"))
