"""Tests for the AEMET client, with a fake HTTP transport (no network)."""

import json
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import httpx
import pytest

from aemet_api.aemet.client import AemetClient
from aemet_api.aemet.errors import (
    AemetAuthError,
    AemetResponseError,
    AemetUnavailableError,
)
from aemet_api.stations import Station

BASE_URL = "https://aemet.test/opendata"
DATA_URL = "https://aemet.test/sh/abc123"

START = datetime(2024, 1, 15, tzinfo=UTC)
END = datetime(2024, 1, 16, tzinfo=UTC)

SAMPLE_ROWS = [
    {"nombre": "JCI Estación meteorológica", "fhora": "2024-01-15T00:00:00", "temp": 1.2},
]


def aemet_json(payload: object, status: int = 200) -> httpx.Response:
    """Build a response encoded like AEMET does (ISO-8859-15)."""
    body = json.dumps(payload, ensure_ascii=False).encode("iso-8859-15")
    return httpx.Response(status, content=body)


def make_client(handler, max_retries: int = 3) -> tuple[AemetClient, list[float]]:
    sleeps: list[float] = []
    http = httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(handler))
    client = AemetClient(
        http, "test-key", max_retries=max_retries, backoff_seconds=1.0, sleep=sleeps.append
    )
    return client, sleeps


def test_two_step_flow_returns_rows_and_sends_key() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if str(request.url) == DATA_URL:
            return aemet_json(SAMPLE_ROWS)
        return aemet_json({"estado": 200, "descripcion": "exito", "datos": DATA_URL})

    client, _ = make_client(handler)

    rows = client.fetch_antarctica(Station.JUAN_CARLOS_I, START, END)

    assert rows == SAMPLE_ROWS
    assert rows[0]["nombre"] == "JCI Estación meteorológica"  # accents survive the encoding
    assert len(seen) == 2
    assert all(r.headers["api_key"] == "test-key" for r in seen)
    assert seen[0].url.path == (
        "/opendata/api/antartida/datos/fechaini/2024-01-15T00:00:00UTC"
        "/fechafin/2024-01-16T00:00:00UTC/estacion/89064"
    )


def test_dates_are_sent_to_aemet_in_utc() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return aemet_json({"estado": 404, "descripcion": "No hay datos"})

    client, _ = make_client(handler)
    madrid = ZoneInfo("Europe/Madrid")

    client.fetch_antarctica(
        Station.GABRIEL_DE_CASTILLA,
        datetime(2024, 7, 1, 2, 0, tzinfo=madrid),  # 02:00 CEST = 00:00 UTC
        datetime(2024, 7, 2, 2, 0, tzinfo=madrid),
    )

    assert "fechaini/2024-07-01T00:00:00UTC" in seen[0].url.path
    assert seen[0].url.path.endswith("/estacion/89070")


def test_no_data_returns_empty_list() -> None:
    client, _ = make_client(lambda r: aemet_json({"estado": 404, "descripcion": "No hay datos"}))

    assert client.fetch_antarctica(Station.JUAN_CARLOS_I, START, END) == []


def test_naive_datetimes_are_rejected() -> None:
    client, _ = make_client(lambda r: aemet_json({}))

    with pytest.raises(ValueError):
        client.fetch_antarctica(Station.JUAN_CARLOS_I, datetime(2024, 1, 15), END)


def test_invalid_key_raises_auth_error_without_retrying() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(401)

    client, sleeps = make_client(handler)

    with pytest.raises(AemetAuthError):
        client.fetch_antarctica(Station.JUAN_CARLOS_I, START, END)
    assert calls == 1
    assert sleeps == []


def test_rate_limit_is_retried_with_backoff_then_succeeds() -> None:
    responses = iter(
        [
            httpx.Response(429),
            httpx.Response(503),
            aemet_json({"estado": 200, "datos": DATA_URL}),
            aemet_json(SAMPLE_ROWS),
        ]
    )
    client, sleeps = make_client(lambda r: next(responses))

    rows = client.fetch_antarctica(Station.JUAN_CARLOS_I, START, END)

    assert rows == SAMPLE_ROWS
    assert sleeps == [1.0, 2.0]  # exponential backoff


def test_gives_up_after_max_retries() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timeout", request=request)

    client, sleeps = make_client(handler, max_retries=3)

    with pytest.raises(AemetUnavailableError):
        client.fetch_antarctica(Station.JUAN_CARLOS_I, START, END)
    assert sleeps == [1.0, 2.0]  # no sleep after the last attempt


def test_unexpected_envelope_raises_response_error() -> None:
    client, _ = make_client(lambda r: aemet_json({"estado": 500, "descripcion": "error interno"}))

    with pytest.raises(AemetResponseError):
        client.fetch_antarctica(Station.JUAN_CARLOS_I, START, END)


@pytest.mark.parametrize("envelope", [[], ["oops"], "text", 42, None])
def test_envelope_that_is_not_an_object_raises_response_error(envelope) -> None:
    client, _ = make_client(lambda r: aemet_json(envelope))

    with pytest.raises(AemetResponseError):
        client.fetch_antarctica(Station.JUAN_CARLOS_I, START, END)


def test_invalid_json_raises_response_error() -> None:
    client, _ = make_client(lambda r: httpx.Response(200, content=b"<html>oops</html>"))

    with pytest.raises(AemetResponseError):
        client.fetch_antarctica(Station.JUAN_CARLOS_I, START, END)


def test_utf8_responses_are_also_decoded() -> None:
    # The metadata endpoint answers in UTF-8, unlike the data endpoint.
    body = json.dumps({"unidad_generadora": "Grupo Antártico"}, ensure_ascii=False)
    client, _ = make_client(lambda r: httpx.Response(200, content=body.encode("utf-8")))

    assert client._get_json("/any")["unidad_generadora"] == "Grupo Antártico"


def test_envelope_400_is_a_response_error() -> None:
    # Real AEMET message for ranges longer than one month.
    envelope = {"estado": 400, "descripcion": "El rango de fechas no puede ser superior a 1 mes"}
    client, _ = make_client(lambda r: aemet_json(envelope))

    with pytest.raises(AemetResponseError, match="superior a 1 mes"):
        client.fetch_antarctica(Station.JUAN_CARLOS_I, START, END)


def test_envelope_429_means_unavailable() -> None:
    client, _ = make_client(lambda r: aemet_json({"estado": 429, "descripcion": "Límite"}))

    with pytest.raises(AemetUnavailableError):
        client.fetch_antarctica(Station.JUAN_CARLOS_I, START, END)
