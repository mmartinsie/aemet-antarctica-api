"""End-to-end tests of the HTTP API, with a fake AEMET behind the service."""

from datetime import datetime

import pytest
from factories import rows_between
from fastapi.testclient import TestClient

from aemet_api.aemet.errors import AemetAuthError, AemetResponseError, AemetUnavailableError
from aemet_api.api import get_service
from aemet_api.main import create_app
from aemet_api.service import MeasurementService

URL = "/api/v1/measurements"
BASE = {"station": "juan_carlos_i", "start": "2024-01-15T00:00:00", "end": "2024-01-15T02:00:00"}


class FakeSource:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[datetime, datetime]] = []

    def fetch_antarctica(self, station, start, end):
        self.calls.append((start, end))
        if self.error:
            raise self.error
        return rows_between(start, end)


@pytest.fixture
def source() -> FakeSource:
    return FakeSource()


@pytest.fixture
def client(source: FakeSource) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_service] = lambda: MeasurementService(source)
    return TestClient(app)


def test_returns_measurements_in_madrid_time(client: TestClient) -> None:
    response = client.get(URL, params=BASE)

    assert response.status_code == 200
    body = response.json()
    assert body["station"] == "Meteo Station Juan Carlos I"
    assert body["timezone"] == "Europe/Madrid"
    assert body["count"] == 12  # 2 hours of 10-minute data, end excluded
    assert body["data"][0]["Datetime"] == "2024-01-15T00:00:00+01:00"
    assert body["data"][0]["Station"] == "Meteo Station Juan Carlos I"  # not AEMET's label


def test_location_changes_how_start_and_end_are_read(client, source) -> None:
    client.get(URL, params={**BASE, "location": "-03:00"})

    start, _ = source.calls[0]
    assert start.isoformat() == "2024-01-15T00:00:00-03:00"


def test_several_data_types(client: TestClient) -> None:
    params = [*BASE.items(), ("data_types", "speed"), ("data_types", "temperature")]

    record = client.get(URL, params=params).json()["data"][0]

    assert set(record) == {"Station", "Datetime", "Speed (m/s)", "Temperature (ºC)"}


def test_hourly_aggregation(client: TestClient) -> None:
    body = client.get(URL, params={**BASE, "aggregation": "hourly"}).json()

    assert body["count"] == 2


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"end": "2024-01-14T00:00:00"}, "later than"),
        ({"end": "2026-01-15T00:00:00"}, "cannot be longer"),
        ({"location": "Mars/Olympus"}, "Unknown time zone"),
        ({"start": "2024-03-31T02:30:00", "end": "2024-03-31T05:00:00"}, "does not exist"),
        ({"start": "2024-01-15T00:00:00+02:00"}, "without offset"),
    ],
)
def test_invalid_parameters_give_422_with_a_clear_message(client, params, message) -> None:
    response = client.get(URL, params={**BASE, **params})

    assert response.status_code == 422
    assert message in response.json()["detail"]


@pytest.mark.parametrize(
    "params",
    [{"station": "vostok"}, {"aggregation": "weekly"}, {"start": "15/01/2024"}],
)
def test_values_outside_the_allowed_lists_give_422(client, params) -> None:
    assert client.get(URL, params={**BASE, **params}).status_code == 422


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (AemetUnavailableError("down"), 503),
        (AemetAuthError("bad key"), 502),
        (AemetResponseError("garbage"), 502),
    ],
)
def test_aemet_errors_are_translated(error, status) -> None:
    app = create_app()
    app.dependency_overrides[get_service] = lambda: MeasurementService(FakeSource(error))

    response = TestClient(app).get(URL, params=BASE)

    assert response.status_code == status
    if status == 503:
        assert response.headers["Retry-After"] == "60"
