"""Tests for cleaning, filtering, aggregation and time zones of the output dataset."""

from datetime import UTC, datetime

import pytest
from factories import make_rows

from aemet_api.processing import Aggregation, DataType, build_dataset, clean_rows
from aemet_api.stations import SOUTH_SHETLANDS_TZ

STATION_NAME = "Meteo Station Juan Carlos I"


def build(rows, start, end, aggregation=Aggregation.NONE, data_types=None):
    return build_dataset(
        rows,
        start=start,
        end=end,
        data_types=data_types or [],
        aggregation=aggregation,
        station_name=STATION_NAME,
        station_tz=SOUTH_SHETLANDS_TZ,
    )


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


# --- Cleaning: the "bugs" found in the real AEMET data -----------------------------


def test_nan_strings_become_null() -> None:
    rows = make_rows(utc(2024, 1, 15), 1, temp="NaN")

    [record] = build(rows, utc(2024, 1, 15), utc(2024, 1, 16))

    assert record["Temperature (ºC)"] is None
    assert record["Pressure (hpa)"] == 980.0


def test_rows_out_of_order_are_sorted_and_duplicates_removed() -> None:
    rows = make_rows(utc(2024, 1, 15), 3)
    rows = [rows[2], rows[0], rows[1], rows[1]]  # disordered + one duplicate

    df = clean_rows(rows)

    assert df.index.is_monotonic_increasing
    assert len(df) == 3


def test_unreadable_timestamps_are_dropped() -> None:
    rows = make_rows(utc(2024, 1, 15), 2)
    rows[0]["fhora"] = "not a date"

    assert len(clean_rows(rows)) == 1


def test_missing_sensor_field_gives_null() -> None:
    rows = make_rows(utc(2024, 1, 15), 1)
    del rows[0]["pres"]

    [record] = build(rows, utc(2024, 1, 15), utc(2024, 1, 16))

    assert record["Pressure (hpa)"] is None


@pytest.mark.parametrize("nombre", ["NaN", "", None])
def test_station_name_does_not_depend_on_aemet_nombre(nombre) -> None:
    # AEMET's "nombre" is free text: it could come as "NaN", empty or null.
    rows = make_rows(utc(2024, 1, 15), 1, nombre=nombre)

    [record] = build(rows, utc(2024, 1, 15), utc(2024, 1, 16))

    assert record["Station"] == STATION_NAME


def test_empty_input() -> None:
    assert build([], utc(2024, 1, 15), utc(2024, 1, 16)) == []


# --- Range and selection ---------------------------------------------------------


def test_range_is_half_open() -> None:
    # AEMET returns 145 rows for one day (both ends included). We keep 144.
    rows = make_rows(utc(2024, 1, 15), 145)

    records = build(rows, utc(2024, 1, 15), utc(2024, 1, 16))

    assert len(records) == 144


@pytest.mark.parametrize(
    ("data_types", "expected_fields"),
    [
        ([], {"Temperature (ºC)", "Pressure (hpa)", "Speed (m/s)"}),
        ([DataType.SPEED], {"Speed (m/s)"}),
        ([DataType.TEMPERATURE, DataType.PRESSURE], {"Temperature (ºC)", "Pressure (hpa)"}),
    ],
)
def test_data_type_selection(data_types, expected_fields) -> None:
    rows = make_rows(utc(2024, 1, 15), 1)

    [record] = build(rows, utc(2024, 1, 15), utc(2024, 1, 16), data_types=data_types)

    assert set(record) == {"Station", "Datetime"} | expected_fields
    assert record["Station"] == STATION_NAME


# --- Aggregation -----------------------------------------------------------------


def test_hourly_mean() -> None:
    rows = make_rows(utc(2024, 1, 15), 6)
    for i, row in enumerate(rows):
        row["vel"] = float(i)  # 0..5 -> mean 2.5

    [record] = build(rows, utc(2024, 1, 15), utc(2024, 1, 16), Aggregation.HOURLY)

    assert record["Speed (m/s)"] == 2.5
    assert record["Datetime"] == "2024-01-15T01:00:00+01:00"


def test_hour_without_data_is_not_invented() -> None:
    rows = make_rows(utc(2024, 1, 15, 0), 6) + make_rows(utc(2024, 1, 15, 2), 6)

    records = build(rows, utc(2024, 1, 15), utc(2024, 1, 16), Aggregation.HOURLY)

    assert [r["Datetime"] for r in records] == [
        "2024-01-15T01:00:00+01:00",
        "2024-01-15T03:00:00+01:00",
    ]


def test_daily_buckets_follow_station_local_day() -> None:
    # 02:00-04:00 UTC is 23:00-01:00 at the station (UTC-3): two local days.
    rows = make_rows(utc(2024, 1, 15, 2), 12)

    records = build(rows, utc(2024, 1, 15), utc(2024, 1, 16), Aggregation.DAILY)

    # Each day starts at 00:00 station time = 03:00 UTC = 04:00 in Madrid (CET).
    assert [r["Datetime"] for r in records] == [
        "2024-01-14T04:00:00+01:00",
        "2024-01-15T04:00:00+01:00",
    ]


def test_monthly_bucket_starts_at_station_midnight() -> None:
    rows = make_rows(utc(2024, 1, 31, 12), 3) + make_rows(utc(2024, 2, 1, 12), 3)

    records = build(rows, utc(2024, 1, 1), utc(2024, 3, 1), Aggregation.MONTHLY)

    assert [r["Datetime"] for r in records] == [
        "2024-01-01T04:00:00+01:00",
        "2024-02-01T04:00:00+01:00",
    ]


# --- Daylight saving time in the output (requirement 9) ------------------------------


def test_spring_dst_output_has_no_gap_or_duplicate() -> None:
    # 2024-03-31 01:00 UTC: Madrid jumps from +01:00 to +02:00.
    rows = make_rows(utc(2024, 3, 31, 0), 18)  # 00:00 -> 02:50 UTC

    records = build(rows, utc(2024, 3, 31), utc(2024, 4, 1))
    stamps = [r["Datetime"] for r in records]

    assert stamps[5] == "2024-03-31T01:50:00+01:00"
    assert stamps[6] == "2024-03-31T03:00:00+02:00"  # 10 minutes later, not one hour
    assert len(stamps) == len(set(stamps)) == 18


def test_spring_dst_hourly() -> None:
    rows = make_rows(utc(2024, 3, 31, 0), 18)

    records = build(rows, utc(2024, 3, 31), utc(2024, 4, 1), Aggregation.HOURLY)

    assert [r["Datetime"] for r in records] == [
        "2024-03-31T01:00:00+01:00",
        "2024-03-31T03:00:00+02:00",
        "2024-03-31T04:00:00+02:00",
    ]


def test_autumn_dst_repeated_hour_is_told_apart_by_offset() -> None:
    # 2024-10-27 01:00 UTC: Madrid goes back from +02:00 to +01:00. 02:xx happens twice.
    rows = make_rows(utc(2024, 10, 27, 0), 12)

    records = build(rows, utc(2024, 10, 27), utc(2024, 10, 28), Aggregation.HOURLY)

    assert [r["Datetime"] for r in records] == [
        "2024-10-27T02:00:00+02:00",
        "2024-10-27T02:00:00+01:00",
    ]
