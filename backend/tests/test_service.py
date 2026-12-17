"""Tests for the service: AEMET calls, cache, freshness and availability."""

import threading
import time
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from factories import rows_between

from aemet_api.aemet.errors import AemetUnavailableError
from aemet_api.processing import Aggregation
from aemet_api.service import (
    CachePolicy,
    MeasurementQuery,
    MeasurementService,
    download_ranges,
    split_range,
    utc_days,
)
from aemet_api.stations import Station
from aemet_api.store import Download


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


class FakeSource:
    """Records each call and answers like AEMET (both ends of the range included).

    `last_published`: AEMET has nothing after this instant (like the real one, which had
    no Antarctic data after 13 March 2026 when we checked in December 2026).
    """

    def __init__(self, delay: float = 0.0) -> None:
        self.calls: list[tuple[datetime, datetime]] = []
        self.error: Exception | None = None
        self.delay = delay
        self.last_published: datetime | None = None

    def fetch_antarctica(self, station, start, end):
        self.calls.append((start, end))
        time.sleep(self.delay)
        if self.error:
            raise self.error
        if self.last_published is not None:
            end = min(end, self.last_published)
        return rows_between(start, end) if start <= end else []


class Clock:
    """A clock that tests can move forward."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def query(start: datetime, end: datetime, **kwargs) -> MeasurementQuery:
    return MeasurementQuery(station=Station.JUAN_CARLOS_I, start=start, end=end, **kwargs)


@pytest.fixture
def source() -> FakeSource:
    return FakeSource()


@pytest.fixture
def clock() -> Clock:
    return Clock(utc(2026, 12, 16, 12))  # long after the 2024 data used in these tests


@pytest.fixture
def service(source, store, clock) -> MeasurementService:
    return MeasurementService(source, store, clock=clock)


# --- From days to AEMET calls ------------------------------------------------------


def test_short_range_is_one_chunk() -> None:
    assert split_range(utc(2024, 1, 1), utc(2024, 1, 15)) == [(utc(2024, 1, 1), utc(2024, 1, 15))]


def test_long_range_is_split_by_month() -> None:
    assert split_range(utc(2024, 1, 10), utc(2024, 3, 20)) == [
        (utc(2024, 1, 10), utc(2024, 2, 10)),
        (utc(2024, 2, 10), utc(2024, 3, 10)),
        (utc(2024, 3, 10), utc(2024, 3, 20)),
    ]


def test_months_are_counted_in_utc() -> None:
    # Counted in Madrid, 10 Oct -> 10 Nov is one month and one hour in UTC (DST ends).
    madrid = ZoneInfo("Europe/Madrid")
    start = datetime(2024, 10, 10, tzinfo=madrid)
    end = datetime(2024, 11, 20, tzinfo=madrid)

    assert split_range(start, end)[0] == (utc(2024, 10, 9, 22), utc(2024, 11, 9, 22))


def test_month_end_is_clamped() -> None:
    # 31 January + 1 month = 29 February 2024 (leap year), not 2 March.
    assert split_range(utc(2024, 1, 31), utc(2024, 3, 31))[0][1] == utc(2024, 2, 29)


def test_utc_days_of_a_range() -> None:
    # 03:00 UTC on the 15th to 03:00 UTC on the 17th touches three UTC days.
    assert utc_days(utc(2024, 1, 15, 3), utc(2024, 1, 17, 3)) == [
        date(2024, 1, 15),
        date(2024, 1, 16),
        date(2024, 1, 17),
    ]
    # An end at midnight is excluded: the 17th is not touched.
    assert utc_days(utc(2024, 1, 15), utc(2024, 1, 17)) == [date(2024, 1, 15), date(2024, 1, 16)]


def test_download_ranges_take_up_to_one_month_per_call() -> None:
    # Day 4 is already cached, but days 1-5 still go in one call.
    days = [date(2024, 1, 1), date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 5)]
    assert download_ranges(days) == [(utc(2024, 1, 1), utc(2024, 1, 6))]

    forty_days = [date(2024, 1, 1) + timedelta(days=i) for i in range(40)]
    assert download_ranges(forty_days) == [
        (utc(2024, 1, 1), utc(2024, 2, 1)),
        (utc(2024, 2, 1), utc(2024, 2, 10)),
    ]


def test_scattered_days_never_multiply_the_calls() -> None:
    # Every other day of a leap year (183 days to download): one call per month, not 183.
    every_other_day = [date(2024, 1, 1) + timedelta(days=i) for i in range(0, 366, 2)]

    calls = download_ranges(every_other_day)

    assert len(calls) <= 13
    for start, end in calls:  # none longer than one month (AEMET's limit)
        assert end <= (pd.Timestamp(start) + pd.DateOffset(months=1)).to_pydatetime()
    downloaded = {day for start, end in calls for day in utc_days(start, end)}
    assert set(every_other_day) <= downloaded


# --- Building the dataset through the cache -----------------------------------------


def test_chunk_borders_are_not_counted_twice(service, source) -> None:
    data = service.get_measurements(query(utc(2024, 1, 1), utc(2024, 3, 1)))

    assert len(source.calls) == 2
    # Jan (31 days) + Feb (29 days) = 60 days of 144 measurements, no duplicates.
    assert len(data) == 60 * 144
    assert len({r["Datetime"] for r in data}) == len(data)


def test_daily_aggregation_through_the_service(service) -> None:
    data = service.get_measurements(
        # 00:00 station time = 03:00 UTC
        query(utc(2024, 1, 1, 3), utc(2024, 1, 3, 3), aggregation=Aggregation.DAILY)
    )

    assert len(data) == 2


# --- Cache: never ask AEMET twice for the same data ---------------------------------


def test_second_request_is_served_from_the_cache(service, source) -> None:
    first = service.get_measurements(query(utc(2024, 1, 1), utc(2024, 1, 2)))
    second = service.get_measurements(query(utc(2024, 1, 1), utc(2024, 1, 2)))

    assert len(source.calls) == 1
    assert second == first


def test_only_missing_days_are_downloaded(service, source) -> None:
    service.get_measurements(query(utc(2024, 1, 1), utc(2024, 1, 11)))  # days 1-10

    service.get_measurements(query(utc(2024, 1, 5), utc(2024, 1, 16)))  # days 5-15

    assert source.calls[-1] == (utc(2024, 1, 11), utc(2024, 1, 16))  # only days 11-15


def test_days_that_have_not_started_are_not_requested(service, source, clock) -> None:
    clock.now = utc(2024, 1, 5, 12)

    service.get_measurements(query(utc(2024, 1, 1), utc(2024, 1, 11)))

    assert source.calls == [(utc(2024, 1, 1), utc(2024, 1, 6))]  # up to today, the 5th


def test_old_days_are_never_downloaded_again(service, source, clock) -> None:
    service.get_measurements(query(utc(2024, 1, 1), utc(2024, 1, 2)))

    clock.now += timedelta(days=365)
    service.get_measurements(query(utc(2024, 1, 1), utc(2024, 1, 2)))

    assert len(source.calls) == 1


def test_recent_days_are_downloaded_again_after_the_ttl(service, source, clock) -> None:
    clock.now = utc(2024, 1, 15, 12)
    today = query(utc(2024, 1, 15), utc(2024, 1, 15, 12))

    service.get_measurements(today)
    clock.now += timedelta(hours=1)
    service.get_measurements(today)  # still fresh
    assert len(source.calls) == 1

    clock.now += timedelta(hours=3)  # 4 hours after the download: older than the 3-hour TTL
    service.get_measurements(today)
    assert len(source.calls) == 2


def test_a_day_aemet_publishes_late_is_not_frozen(service, source, clock) -> None:
    # Like the real AEMET in December 2026: nothing published after 13 March.
    source.last_published = utc(2026, 3, 13, 19, 50)
    april = query(utc(2026, 4, 1), utc(2026, 4, 2))
    assert service.get_measurements(april) == []  # downloaded long after it ended...

    clock.now += timedelta(hours=1)
    service.get_measurements(april)
    assert len(source.calls) == 1  # ...the empty day is fresh for 3 hours, like a recent one

    source.last_published = None  # AEMET publishes the missing months
    clock.now += timedelta(hours=3)
    assert len(service.get_measurements(april)) == 144
    assert len(source.calls) == 2


@pytest.mark.parametrize(
    ("downloaded_at", "measurements", "now", "fresh"),
    [
        # Downloaded once the day was final (it ended on the 16th, + 3 days) and complete:
        # never expires.
        (utc(2024, 1, 20), 144, utc(2026, 1, 1), True),
        # Downloaded while recent: fresh for 3 hours...
        (utc(2024, 1, 16, 10), 144, utc(2024, 1, 16, 12), True),
        (utc(2024, 1, 16, 10), 144, utc(2024, 1, 16, 14), False),
        # ...and it does not become final by itself: it needs one more download.
        (utc(2024, 1, 16, 10), 144, utc(2026, 1, 1), False),
        # Old but incomplete (AEMET may publish the rest later): fresh for 3 hours only.
        (utc(2024, 1, 20), 0, utc(2024, 1, 20, 2), True),
        (utc(2024, 1, 20), 120, utc(2026, 1, 1), False),
    ],
)
def test_cache_policy(downloaded_at, measurements, now, fresh) -> None:
    download = Download(downloaded_at, measurements)
    assert CachePolicy().is_fresh(date(2024, 1, 15), download, now) is fresh


# --- Where the published data ends ---------------------------------------------------


def test_latest_measurement_looks_back_one_month_at_a_time(service, source) -> None:
    # Today is 16 Dec 2026 and AEMET's newest data is from 13 March, like in reality.
    source.last_published = utc(2026, 3, 13, 19, 50)

    assert service.latest_measurement(Station.JUAN_CARLOS_I) == utc(2026, 3, 13, 19, 50)
    # One call per UTC month, newest first, from December (up to today) to March.
    assert source.calls[0] == (utc(2026, 12, 1), utc(2026, 12, 17))
    assert source.calls[1] == (utc(2026, 11, 1), utc(2026, 12, 1))
    assert source.calls[-1] == (utc(2026, 3, 1), utc(2026, 4, 1))
    assert len(source.calls) == 10

    # The second time, everything comes from the cache.
    assert service.latest_measurement(Station.JUAN_CARLOS_I) == utc(2026, 3, 13, 19, 50)
    assert len(source.calls) == 10


def test_latest_measurement_uses_the_cache_when_aemet_is_down(service, source, clock) -> None:
    source.last_published = utc(2026, 3, 13, 19, 50)
    service.latest_measurement(Station.JUAN_CARLOS_I)  # the cache learns where the data ends
    calls_before = len(source.calls)

    clock.now += timedelta(days=1)  # a new day, not cached yet...
    source.error = AemetUnavailableError("down")  # ...and AEMET is down

    assert service.latest_measurement(Station.JUAN_CARLOS_I) == utc(2026, 3, 13, 19, 50)
    assert len(source.calls) == calls_before + 1  # it tried once, then only read the cache


def test_latest_measurement_without_cache_raises_when_aemet_is_down(service, source) -> None:
    source.error = AemetUnavailableError("down")

    with pytest.raises(AemetUnavailableError):
        service.latest_measurement(Station.JUAN_CARLOS_I)
    assert len(source.calls) == 1  # not one failing call per month


def test_latest_measurement_gives_up_after_24_months(service, source) -> None:
    source.last_published = utc(2020, 1, 1)

    assert service.latest_measurement(Station.JUAN_CARLOS_I) is None
    assert len(source.calls) == 24


# --- High availability --------------------------------------------------------------


def test_aemet_down_serves_expired_cached_data(service, source, clock) -> None:
    clock.now = utc(2024, 1, 15, 12)
    yesterday = query(utc(2024, 1, 14), utc(2024, 1, 15))
    service.get_measurements(yesterday)

    clock.now += timedelta(days=1)  # the day expired...
    source.error = AemetUnavailableError("down")  # ...and AEMET is down

    data = service.get_measurements(yesterday)

    assert len(source.calls) == 2  # it tried
    assert len(data) == 144  # and served what it had


def test_aemet_down_without_cached_data_raises(service, source) -> None:
    source.error = AemetUnavailableError("down")

    with pytest.raises(AemetUnavailableError):
        service.get_measurements(query(utc(2024, 1, 1), utc(2024, 1, 2)))


# --- Concurrency --------------------------------------------------------------------


def test_simultaneous_requests_download_only_once(store, clock) -> None:
    source = FakeSource(delay=0.2)  # a slow AEMET, so both requests overlap
    same_day = query(utc(2024, 1, 1), utc(2024, 1, 2))
    results: list[list] = []

    def request() -> None:
        # One service per request, like the API does; the cache is shared.
        results.append(MeasurementService(source, store, clock=clock).get_measurements(same_day))

    threads = [threading.Thread(target=request) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(source.calls) == 1
    assert [len(r) for r in results] == [144, 144]
