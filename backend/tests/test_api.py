"""End-to-end tests of the HTTP API, with a fake AEMET behind the service."""

from datetime import UTC, datetime

import httpx
import pytest
from factories import rows_between
from fastapi.testclient import TestClient

from aemet_api.aemet.errors import AemetAuthError, AemetResponseError, AemetUnavailableError
from aemet_api.api import get_service
from aemet_api.main import create_app
from aemet_api.service import MeasurementService

URL = "/api/v1/measurements"
BASE = {"station": "juan_carlos_i", "start": "2024-01-15T00:00:00", "end": "2024-01-15T02:00:00"}


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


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
def client(source: FakeSource, store) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_service] = lambda: MeasurementService(source, store)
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
    # Without aggregation, the period is the requested one.
    assert body["period_start"] == "2024-01-15T00:00:00+01:00"
    assert body["period_end"] == "2024-01-15T02:00:00+01:00"


def test_daily_aggregation_returns_complete_station_days(client, source) -> None:
    params = {**BASE, "end": "2024-01-17T00:00:00", "aggregation": "daily"}

    body = client.get(URL, params=params).json()

    # Madrid dates 15 and 16 -> station days 15 and 16 (00:00 there = 04:00 in Madrid).
    assert body["period_start"] == "2024-01-15T04:00:00+01:00"
    assert body["period_end"] == "2024-01-17T04:00:00+01:00"
    assert [r["Datetime"] for r in body["data"]] == [
        "2024-01-15T04:00:00+01:00",
        "2024-01-16T04:00:00+01:00",
    ]
    # Each mean comes with its count, right after it.
    assert list(body["data"][0]) == [
        "Station",
        "Datetime",
        "Temperature (ºC)",
        "Temperature samples",
        "Pressure (hpa)",
        "Pressure samples",
        "Speed (m/s)",
        "Speed samples",
    ]
    assert body["data"][0]["Speed samples"] == 144


def test_location_changes_how_start_and_end_are_read(client) -> None:
    body = client.get(URL, params={**BASE, "location": "-03:00"}).json()

    # 00:00 at -03:00 = 03:00 UTC = 04:00 in Madrid.
    assert body["period_start"] == "2024-01-15T04:00:00+01:00"


def test_several_data_types(client: TestClient) -> None:
    params = [*BASE.items(), ("data_types", "speed"), ("data_types", "temperature")]

    record = client.get(URL, params=params).json()["data"][0]

    # Always in the same order (temperature, pressure, speed), whatever the request order.
    assert list(record) == ["Station", "Datetime", "Temperature (ºC)", "Speed (m/s)"]


def test_hourly_aggregation(client: TestClient) -> None:
    body = client.get(URL, params={**BASE, "aggregation": "hourly"}).json()

    assert body["count"] == 2
    assert body["data"][0]["Temperature samples"] == 6


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"end": "2024-01-14T00:00:00"}, "later than"),
        ({"end": "2026-01-15T00:00:00"}, "cannot be longer"),
        ({"location": "Mars/Olympus"}, "Unknown time zone"),
        ({"start": "2024-03-31T02:30:00", "end": "2024-03-31T05:00:00"}, "does not exist"),
        ({"start": "2024-01-15T00:00:00+02:00"}, "without offset"),
        ({"aggregation": "daily"}, "too short"),  # BASE covers only two hours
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


def test_full_stack_with_a_fake_aemet_server() -> None:
    """The real wiring (settings, AEMET client, cache) with a fake AEMET behind HTTP."""
    requests: list[str] = []

    def fake_aemet(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        if request.url.path.startswith("/sh/"):  # second step: the data
            return httpx.Response(200, json=rows_between(utc(2024, 1, 14), utc(2024, 1, 16)))
        return httpx.Response(200, json={"estado": 200, "datos": "https://aemet.test/sh/x"})

    with (
        TestClient(create_app()) as client,  # "with" runs the start-up: creates the cache
        httpx.Client(
            base_url="https://aemet.test", transport=httpx.MockTransport(fake_aemet)
        ) as http,
    ):
        client.app.state.http = http
        first = client.get(URL, params=BASE)
        second = client.get(URL, params=BASE)

    assert first.status_code == second.status_code == 200
    assert first.json()["count"] == second.json()["count"] == 12
    assert len(requests) == 2  # envelope + data for the first request; the second hit the cache


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (AemetUnavailableError("down"), 503),
        (AemetAuthError("bad key"), 502),
        (AemetResponseError("garbage"), 502),
    ],
)
def test_aemet_errors_are_translated(error, status, store) -> None:
    # The cache is empty, so there is nothing to serve instead.
    app = create_app()
    app.dependency_overrides[get_service] = lambda: MeasurementService(FakeSource(error), store)

    response = TestClient(app).get(URL, params=BASE)

    assert response.status_code == status
    if status == 503:
        assert response.headers["Retry-After"] == "60"


# --- GET /api/v1/stations/{station}/latest -----------------------------------------


class SourceUntil:
    """A fake AEMET whose newest data is at `last` (the real one can be months late)."""

    def __init__(self, last: datetime) -> None:
        self.last = last

    def fetch_antarctica(self, station, start, end):
        end = min(end, self.last)
        return rows_between(start, end) if start <= end else []


def latest_client(source, store) -> TestClient:
    def clock() -> datetime:
        return utc(2024, 3, 20)  # a fixed "now", so the months looked back are known

    app = create_app()
    app.dependency_overrides[get_service] = lambda: MeasurementService(source, store, clock=clock)
    return TestClient(app)


def test_latest_gives_the_newest_data_in_madrid_time(store) -> None:
    client = latest_client(SourceUntil(utc(2024, 1, 15, 12)), store)

    response = client.get("/api/v1/stations/juan_carlos_i/latest")

    assert response.status_code == 200
    assert response.json() == {
        "station": "Meteo Station Juan Carlos I",
        "latest": "2024-01-15T13:00:00+01:00",
    }


def test_latest_is_null_without_data_in_24_months(store) -> None:
    client = latest_client(SourceUntil(utc(2020, 1, 1)), store)

    assert client.get("/api/v1/stations/gabriel_de_castilla/latest").json()["latest"] is None


def test_latest_of_an_unknown_station_gives_422(store) -> None:
    client = latest_client(SourceUntil(utc(2024, 1, 15)), store)

    assert client.get("/api/v1/stations/vostok/latest").status_code == 422


def test_latest_translates_aemet_errors(store) -> None:
    client = latest_client(FakeSource(AemetUnavailableError("down")), store)

    response = client.get("/api/v1/stations/juan_carlos_i/latest")

    assert response.status_code == 503
    assert response.headers["Retry-After"] == "60"
