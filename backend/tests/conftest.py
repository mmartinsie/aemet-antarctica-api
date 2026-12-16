import pytest

from aemet_api.config import get_settings


@pytest.fixture(autouse=True)
def _fake_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never use a real key and never call the real AEMET."""
    monkeypatch.setenv("AEMET_API_KEY", "test-key")
    get_settings.cache_clear()  # make every test read the environment again
