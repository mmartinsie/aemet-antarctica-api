"""HTTP layer: parameters, validation and error codes. No business logic here."""

import logging
from datetime import datetime, timedelta
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from aemet_api.aemet.client import AemetClient
from aemet_api.aemet.errors import AemetAuthError, AemetResponseError, AemetUnavailableError
from aemet_api.config import Settings, get_settings
from aemet_api.processing import Aggregation, DataType
from aemet_api.service import MeasurementQuery, MeasurementService
from aemet_api.stations import Station
from aemet_api.timezones import MADRID, InvalidTimeError, localize, parse_timezone

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["measurements"])


class MeasurementsResponse(BaseModel):
    station: str
    aggregation: Aggregation
    timezone: str
    count: int
    data: list[dict[str, Any]]


def get_service(request: Request) -> MeasurementService:
    """Dependency: one AEMET client per request, over the app's shared HTTP connection pool."""
    settings: Settings = get_settings()
    http: httpx.Client = request.app.state.http
    client = AemetClient(
        http,
        settings.aemet_api_key.get_secret_value(),
        max_retries=settings.aemet_max_retries,
        backoff_seconds=settings.aemet_backoff_seconds,
    )
    return MeasurementService(client)


@router.get(
    "/measurements",
    response_model=MeasurementsResponse,
    summary="Weather measurements of one Antarctic station",
    responses={
        422: {"description": "Invalid parameters (dates, time zone, range)"},
        502: {"description": "AEMET answered with an error or unreadable data"},
        503: {"description": "AEMET is unavailable; try again later"},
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
    aggregation: Annotated[Aggregation, Query()] = Aggregation.NONE,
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

    query = MeasurementQuery(
        station=station,
        start=start_at,
        end=end_at,
        aggregation=aggregation,
        data_types=sorted(set(data_types or [])),
    )

    try:
        data = service.get_measurements(query)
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

    return MeasurementsResponse(
        station=station.display_name,
        aggregation=aggregation,
        timezone=str(MADRID),
        count=len(data),
        data=data,
    )
