from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from factories import rows_between

from aemet_api.processing import Aggregation
from aemet_api.service import MeasurementQuery, MeasurementService, split_range
from aemet_api.stations import Station


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


class FakeSource:
    """Records each call and answers like AEMET (both ends of the range included)."""

    def __init__(self) -> None:
        self.calls: list[tuple[datetime, datetime]] = []

    def fetch_antarctica(self, station, start, end):
        self.calls.append((start, end))
        return rows_between(start, end)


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


def test_chunk_borders_are_not_counted_twice() -> None:
    source = FakeSource()
    service = MeasurementService(source)

    data = service.get_measurements(
        MeasurementQuery(station=Station.JUAN_CARLOS_I, start=utc(2024, 1, 1), end=utc(2024, 3, 1))
    )

    assert len(source.calls) == 2
    # Jan (31 days) + Feb (29 days) = 60 days of 144 measurements, no duplicates.
    assert len(data) == 60 * 144
    assert len({r["Datetime"] for r in data}) == len(data)


def test_daily_aggregation_through_the_service() -> None:
    service = MeasurementService(FakeSource())

    data = service.get_measurements(
        MeasurementQuery(
            station=Station.JUAN_CARLOS_I,
            start=utc(2024, 1, 1, 3),  # 00:00 station time
            end=utc(2024, 1, 3, 3),
            aggregation=Aggregation.DAILY,
        )
    )

    assert len(data) == 2
