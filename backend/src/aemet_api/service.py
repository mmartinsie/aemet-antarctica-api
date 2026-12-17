"""Use case: get the measurements a user asked for, through the SQLite cache.

    API (validation, HTTP codes) -> service (orchestration) -> client (AEMET), store (SQLite)
                                                             -> processing (pure functions)

AEMET updates its data only a few times per day, so we never ask it for data we already
have. For each request the service:
  1. Lists the UTC days the request touches (days that have not started yet are skipped).
  2. Finds the days never downloaded or no longer fresh (see CachePolicy).
  3. Downloads them in calls of at most one month: never more calls than months asked.
  4. Reads the measurements from the store and builds the dataset.

High availability: if AEMET fails but the store has the days (even expired), we serve
them and log a warning. Only data we never had produces an error.
"""

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol

import pandas as pd

from aemet_api.aemet.errors import AemetError
from aemet_api.processing import Aggregation, DataType, build_dataset, clean_rows
from aemet_api.stations import Station
from aemet_api.store import Download, MeasurementStore

logger = logging.getLogger(__name__)

# AEMET rejects ranges longer than one month:
# estado=400 "El rango de fechas no puede ser superior a 1 mes" (checked with real calls).
MAX_CHUNK = pd.DateOffset(months=1)

ONE_DAY = timedelta(days=1)
MEASUREMENTS_PER_DAY = 144  # one every 10 minutes

# How far back latest_measurement looks: AEMET was 9 months behind in December 2026.
LATEST_LOOKBACK_MONTHS = 24

# One lock per station, shared by every request of this process (FastAPI serves `def`
# endpoints from a thread pool). Only one request at a time downloads a station's data;
# the others wait and then find it in the cache, instead of calling AEMET again.
_DOWNLOAD_LOCKS = {station: threading.Lock() for station in Station}


class MeasurementSource(Protocol):
    """Anything that returns raw AEMET rows: the real client or a fake in tests.

    It raises an AemetError when AEMET fails.
    """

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


@dataclass(frozen=True)
class CachePolicy:
    """When a downloaded day is still good.

    * A day is final, and never downloaded again, when it was downloaded once it was
      already `settle` old AND it has all its measurements: AEMET no longer changes it.
    * Any other day is downloaded again after `ttl`: a recent day, a day downloaded while
      it was recent, or a day with missing measurements. AEMET may still add or correct
      rows, and it can publish months late (checked with real calls, December 2026: no
      Antarctic data after 13 March 2026), so a gap is never frozen in the cache.
    """

    ttl: timedelta = timedelta(hours=3)
    settle: timedelta = timedelta(days=3)

    def is_fresh(self, day: date, download: Download, now: datetime) -> bool:
        settled = download.at >= day_start(day) + ONE_DAY + self.settle
        if settled and download.measurements >= MEASUREMENTS_PER_DAY:
            return True
        return now - download.at < self.ttl


DEFAULT_POLICY = CachePolicy()


def day_start(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def utc_days(start: datetime, end: datetime) -> list[date]:
    """The UTC days that the interval [start, end) touches."""
    first = start.astimezone(UTC).date()
    last = (end.astimezone(UTC) - timedelta(microseconds=1)).date()
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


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


def download_ranges(days: list[date]) -> list[tuple[datetime, datetime]]:
    """Group the days to download into AEMET calls of at most one month each.

    A call starts at the first day still to download and takes every day to download up to
    one month later, even with cached days in between (they are simply downloaded again).
    So gaps spread over a range never multiply the calls: one month of days costs one call,
    and a 366-day request at most 13.
    """
    calls: list[tuple[datetime, datetime]] = []
    limit = datetime.min.replace(tzinfo=UTC)  # where the current call reaches one month
    for day in sorted(days):
        start, end = day_start(day), day_start(day + ONE_DAY)
        if end <= limit:
            calls[-1] = (calls[-1][0], end)  # the current call grows to this day
        else:
            calls.append((start, end))
            limit = (pd.Timestamp(start) + MAX_CHUNK).to_pydatetime()
    return calls


def _utc_now() -> datetime:
    return datetime.now(UTC)


class MeasurementService:
    def __init__(
        self,
        source: MeasurementSource,
        store: MeasurementStore,
        policy: CachePolicy = DEFAULT_POLICY,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        # The clock is injected so that tests can move time forward.
        self._source = source
        self._store = store
        self._policy = policy
        self._clock = clock

    def get_measurements(self, query: MeasurementQuery) -> list[dict[str, Any]]:
        now = self._clock()
        # A day that has not started yet cannot have data: do not ask AEMET for it.
        days = [day for day in utc_days(query.start, query.end) if day_start(day) <= now]
        self._update_cache(query.station, days, now)

        measurements = self._store.read(query.station.aemet_id, query.start, query.end)
        return build_dataset(
            measurements,
            start=query.start,
            end=query.end,
            data_types=query.data_types,
            aggregation=query.aggregation,
            station_name=query.station.display_name,
            station_tz=query.station.timezone,
        )

    def latest_measurement(self, station: Station) -> datetime | None:
        """The newest measurement of `station` with a valid value (UTC), or None.

        AEMET has no "latest data" call and can publish months late, so we look back one
        UTC calendar month at a time (one AEMET call each), newest first, through the
        cache: the first time it costs one call per month without data; after that the
        cached days answer, and the empty ones are asked again only once they expire.

        If AEMET fails, we stop calling it and keep looking in the cache only: the newest
        data we already know is better than an error (it raises only if the cache has none).
        """
        now = self._clock()
        failure: AemetError | None = None
        month_start = datetime(now.year, now.month, 1, tzinfo=UTC)
        for _ in range(LATEST_LOOKBACK_MONTHS):
            month_end = (pd.Timestamp(month_start) + MAX_CHUNK).to_pydatetime()
            days = [day for day in utc_days(month_start, month_end) if day_start(day) <= now]
            if failure is None:
                try:
                    self._update_cache(station, days, now)
                except AemetError as exc:
                    failure = exc
            latest = self._store.latest(station.aemet_id, month_start, month_end)
            if latest is not None:
                if failure is not None:
                    logger.warning(
                        "AEMET failed (%s): newest data of station=%s taken from the cache",
                        failure,
                        station.name,
                    )
                return latest
            month_start = (pd.Timestamp(month_start) - MAX_CHUNK).to_pydatetime()
        if failure is not None:
            raise failure
        return None

    def _update_cache(self, station: Station, days: list[date], now: datetime) -> None:
        """Download the days that are missing from the cache or no longer fresh."""
        if not self._days_to_download(station, days, now):
            logger.info("Cache hit station=%s days=%d", station.name, len(days))
            return

        with _DOWNLOAD_LOCKS[station]:
            # Check again: another request may have downloaded them while we waited.
            missing = self._days_to_download(station, days, now)
            logger.info(
                "Cache miss station=%s days=%d to_download=%d",
                station.name,
                len(days),
                len(missing),
            )
            for start, end in download_ranges(missing):
                self._download(station, start, end, now)

    def _days_to_download(self, station: Station, days: list[date], now: datetime) -> list[date]:
        downloads = self._store.downloads(station.aemet_id, days)
        return [
            day
            for day in days
            if day not in downloads or not self._policy.is_fresh(day, downloads[day], now)
        ]

    def _download(self, station: Station, start: datetime, end: datetime, now: datetime) -> None:
        days = utc_days(start, end)
        began = time.perf_counter()
        try:
            rows = self._source.fetch_antarctica(station, start, end)
        except AemetError as exc:
            if len(self._store.downloads(station.aemet_id, days)) == len(days):
                # We have every day of this call, only expired: better old data than none.
                logger.warning(
                    "AEMET failed (%s): serving cached data for station=%s %s -> %s",
                    exc,
                    station.name,
                    start.date(),
                    end.date(),
                )
                return
            raise

        logger.info(
            "AEMET call station=%s %s -> %s: %d rows in %.2f s",
            station.name,
            start.date(),
            end.date(),
            len(rows),
            time.perf_counter() - began,
        )
        self._store.save(station.aemet_id, clean_rows(rows), days, downloaded_at=now)
