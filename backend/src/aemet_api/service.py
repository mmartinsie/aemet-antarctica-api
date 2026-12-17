"""Use case: get the measurements a user asked for.

This layer sits between the HTTP API and the AEMET client:
  API (validation, HTTP codes) -> service (orchestration) -> client (AEMET) + processing

Today it splits long ranges and calls AEMET. In Part 2 the SQLite cache plugs in here,
without touching the API or the client.
"""

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

import pandas as pd

from aemet_api.processing import Aggregation, DataType, build_dataset
from aemet_api.stations import Station

logger = logging.getLogger(__name__)

# AEMET rejects ranges longer than one month:
# estado=400 "El rango de fechas no puede ser superior a 1 mes" (checked with real calls).
MAX_CHUNK = pd.DateOffset(months=1)


class MeasurementSource(Protocol):
    """Anything that can return raw AEMET rows: the real client or a fake in tests."""

    def fetch_antarctica(
        self, station: Station, start: datetime, end: datetime
    ) -> list[dict[str, Any]]: ...


@dataclass(frozen=True)
class MeasurementQuery:
    station: Station
    start: datetime  # timezone-aware; with an aggregation, aligned with align_to_periods
    end: datetime  # timezone-aware, exclusive
    aggregation: Aggregation = Aggregation.NONE
    data_types: list[DataType] = field(default_factory=list)


def split_range(start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """Split [start, end) into consecutive chunks of at most one calendar month, in UTC.

    AEMET reads the dates in UTC, so we count the months in UTC too. A month counted in a
    zone with DST is one hour longer in UTC when it crosses the October change, and AEMET
    could reject it as longer than one month.
    """
    chunks = []
    current, end = start.astimezone(UTC), end.astimezone(UTC)
    while current < end:
        chunk_end = min((pd.Timestamp(current) + MAX_CHUNK).to_pydatetime(), end)
        chunks.append((current, chunk_end))
        current = chunk_end
    return chunks


class MeasurementService:
    def __init__(self, source: MeasurementSource) -> None:
        self._source = source

    def get_measurements(self, query: MeasurementQuery) -> list[dict[str, Any]]:
        chunks = split_range(query.start, query.end)
        logger.info(
            "Query station=%s %s -> %s aggregation=%s in %d chunk(s)",
            query.station.name,
            query.start.isoformat(),
            query.end.isoformat(),
            query.aggregation.value,
            len(chunks),
        )

        rows: list[dict[str, Any]] = []
        for chunk_start, chunk_end in chunks:
            rows.extend(self._source.fetch_antarctica(query.station, chunk_start, chunk_end))

        # AEMET includes both ends of each range, so chunk borders come twice:
        # build_dataset removes duplicated timestamps.
        return build_dataset(
            rows,
            start=query.start,
            end=query.end,
            data_types=query.data_types,
            aggregation=query.aggregation,
            station_name=query.station.display_name,
            station_tz=query.station.timezone,
        )
