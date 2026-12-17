import sqlite3

from fastapi.testclient import TestClient

from aemet_api.main import create_app


def test_health_returns_ok() -> None:
    client = TestClient(create_app())

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_when_the_database_answers() -> None:
    # "with" runs the start-up, which creates the (temporary) cache database.
    with TestClient(create_app()) as client:
        response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_not_ready_when_the_database_fails(monkeypatch) -> None:
    def broken() -> None:
        raise sqlite3.OperationalError("disk I/O error")

    with TestClient(create_app()) as client:
        monkeypatch.setattr(client.app.state.store, "check", broken)
        response = client.get("/health/ready")

    assert response.status_code == 503
