"""HTTP layer: parameters, validation and error codes. No business logic here."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from aemet_api.aemet.client import AemetClient
from aemet_api.aemet.errors import AemetAuthError, AemetResponseError, AemetUnavailableError
from aemet_api.config import Settings, get_settings
from aemet_api.processing import Aggregation, DataType, align_to_periods
from aemet_api.service import CachePolicy, MeasurementQuery, MeasurementService
from aemet_api.stations import Station
from aemet_api.timezones import MADRID, InvalidTimeError, localize, parse_timezone

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["measurements"])

_PERIOD_NAMES = {Aggregation.HOURLY: "hour", Aggregation.DAILY: "day", Aggregation.MONTHLY: "month"}


class MeasurementsResponse(BaseModel):
    station: str
    aggregation: Aggregation
    timezone: str
    period_start: datetime = Field(description="Start of the period actually covered (Madrid)")
    period_end: datetime = Field(description="End of the period actually covered, exclusive")
    count: int
    data: list[dict[str, Any]]


class LatestResponse(BaseModel):
    station: str
    latest: datetime | None = Field(
        description="Newest measurement with a valid value (Madrid time); "
        "null if there is none in the last 24 months"
    )


def get_service(request: Request) -> MeasurementService:
    """Dependency: one service per request, over the app's shared HTTP pool and cache."""
    settings: Settings = get_settings()
    http: httpx.Client = request.app.state.http
    client = AemetClient(
        http,
        settings.aemet_api_key.get_secret_value(),
        max_retries=settings.aemet_max_retries,
        backoff_seconds=settings.aemet_backoff_seconds,
    )
    policy = CachePolicy(
        ttl=timedelta(minutes=settings.cache_ttl_minutes),
        settle=timedelta(days=settings.cache_settle_days),
    )
    return MeasurementService(client, request.app.state.store, policy)


@contextmanager
def aemet_errors_as_http() -> Iterator[None]:
    """Turn AEMET failures into the HTTP answers our users get, the same for every endpoint."""
    try:
        yield
    except AemetUnavailableError as exc:
        raise HTTPException(
            status_code=503,
            detail="AEMET is not available right now. Please try again in a few minutes.",
            headers={"Retry-After": "60"},
        ) from exc
    except AemetAuthError as exc:
        # Our key is wrong or blocked: an operations problem, not the user's.
        logger.error("AEMET authentication failed: %s", exc)
        raise HTTPException(status_code=502, detail="Upstream authentication failed") from exc
    except AemetResponseError as exc:
        raise HTTPException(status_code=502, detail="AEMET returned an invalid answer") from exc


_AEMET_ERRORS: dict[int | str, dict[str, Any]] = {
    502: {"description": "AEMET answered with an error or unreadable data"},
    503: {"description": "AEMET is unavailable; try again later"},
}


@router.get(
    "/measurements",
    response_model=MeasurementsResponse,
    summary="Weather measurements of one Antarctic station",
    responses={
        422: {"description": "Invalid parameters (dates, time zone, range)"},
        **_AEMET_ERRORS,
    },
)
def get_measurements(
    service: Annotated[MeasurementService, Depends(get_service)],
    settings: Annotated[Settings, Depends(get_settings)],
    station: Annotated[Station, Query(description="Meteo station")],
    start: Annotated[datetime, Query(description="Start, format AAAA-MM-DDTHH:MM:SS")],
    end: Annotated[datetime, Query(description="End (exclusive), format AAAA-MM-DDTHH:MM:SS")],
    location: Annotated[
        str | None,
        Query(description="Time zone of start/end: 'Europe/Berlin' or '+02:00'. Default: Madrid"),
    ] = None,
    aggregation: Annotated[
        Aggregation,
        Query(
            description="Aggregated rows are complete hours, days or months of the station: "
            "start and end move to the nearest boundary (see period_start and period_end). "
            "They also carry '<Type> samples': the valid measurements behind each mean"
        ),
    ] = Aggregation.NONE,
    data_types: Annotated[
        list[DataType] | None,
        Query(description="Zero to three types. None selected = all"),
    ] = None,
) -> MeasurementsResponse:
    try:
        if start.tzinfo or end.tzinfo:
            raise InvalidTimeError(
                "Send start and end without offset; use the 'location' parameter for it"
            )
        tz = parse_timezone(location)
        start_at, end_at = localize(start, tz), localize(end, tz)
    except InvalidTimeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if end_at <= start_at:
        raise HTTPException(status_code=422, detail="'end' must be later than 'start'")
    if end_at - start_at > timedelta(days=settings.max_range_days):
        raise HTTPException(
            status_code=422,
            detail=f"The range cannot be longer than {settings.max_range_days} days",
        )

    # With an aggregation, every row must be a complete period of the station.
    start_at, end_at = align_to_periods(start_at, end_at, aggregation, station.timezone)
    if end_at <= start_at:
        raise HTTPException(
            status_code=422,
            detail=f"The range is too short for {aggregation.value} aggregation: "
            f"it must include most of one station {_PERIOD_NAMES[aggregation]}",
        )

    selected = set(data_types or [])
    query = MeasurementQuery(
        station=station,
        start=start_at,
        end=end_at,
        aggregation=aggregation,
        data_types=[t for t in DataType if t in selected],  # always in the same order
    )

    with aemet_errors_as_http():
        data = service.get_measurements(query)

    return MeasurementsResponse(
        station=station.display_name,
        aggregation=aggregation,
        timezone=str(MADRID),
        period_start=start_at.astimezone(MADRID),
        period_end=end_at.astimezone(MADRID),
        count=len(data),
        data=data,
    )


@router.get(
    "/stations/{station}/latest",
    response_model=LatestResponse,
    summary="Where the published data of one station ends",
    description="AEMET can publish months late, so 'the last 30 days' may be empty. The page "
    "uses this to open on the newest data. The first call can take a few seconds (one AEMET "
    "call per month without data); later calls come from the cache.",
    responses=_AEMET_ERRORS,
)
def get_latest(
    service: Annotated[MeasurementService, Depends(get_service)],
    station: Station,
) -> LatestResponse:
    with aemet_errors_as_http():
        latest = service.latest_measurement(station)
    return LatestResponse(
        station=station.display_name,
        latest=latest.astimezone(MADRID) if latest else None,
    )
