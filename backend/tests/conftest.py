from collections.abc import Iterator

import pytest

from aemet_api.config import get_settings
from aemet_api.store import MeasurementStore


@pytest.fixture(autouse=True)
def _test_settings(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """Tests never use a real key, never call the real AEMET, and use a temporary database."""
    monkeypatch.setenv("AEMET_API_KEY", "test-key")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "app.sqlite3"))
    get_settings.cache_clear()  # make every test read the environment again


@pytest.fixture
def store(tmp_path) -> Iterator[MeasurementStore]:
    """An empty cache in a temporary SQLite file."""
    store = MeasurementStore(str(tmp_path / "cache.sqlite3"))
    store.initialize()
    yield store
    store.close()
