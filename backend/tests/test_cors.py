"""The browser front-end (another origin) may read the API; other web pages may not."""

from fastapi.testclient import TestClient

from aemet_api.config import get_settings
from aemet_api.main import create_app

FRONTEND = "http://localhost:5173"


def test_the_frontend_origin_is_allowed() -> None:
    client = TestClient(create_app())

    response = client.get("/health", headers={"Origin": FRONTEND})

    assert response.headers["access-control-allow-origin"] == FRONTEND


def test_other_origins_are_not_allowed() -> None:
    client = TestClient(create_app())

    response = client.get("/health", headers={"Origin": "https://evil.example.com"})

    # The answer is sent, but without the header the browser does not let the page read it.
    assert "access-control-allow-origin" not in response.headers


def test_preflight_allows_get_only() -> None:
    client = TestClient(create_app())
    preflight = {"Origin": FRONTEND, "Access-Control-Request-Method": "GET"}

    allowed = client.options("/api/v1/measurements", headers=preflight)
    denied = client.options(
        "/api/v1/measurements", headers={**preflight, "Access-Control-Request-Method": "DELETE"}
    )

    assert allowed.status_code == 200
    assert denied.status_code == 400


def test_origins_come_from_the_settings(monkeypatch) -> None:
    monkeypatch.setenv("CORS_ORIGINS", '["https://traders.example.com"]')
    get_settings.cache_clear()
    client = TestClient(create_app())

    response = client.get("/health", headers={"Origin": "https://traders.example.com"})

    assert response.headers["access-control-allow-origin"] == "https://traders.example.com"
