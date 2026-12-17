"""Tests for cleaning, filtering, aggregation and time zones of the output dataset."""

from datetime import UTC, datetime

import pytest
from factories import make_rows

from aemet_api.processing import (
    Aggregation,
    DataType,
    align_to_periods,
    build_dataset,
    clean_rows,
)
from aemet_api.stations import SOUTH_SHETLANDS_TZ
from aemet_api.timezones import MADRID, localize

STATION_NAME = "Meteo Station Juan Carlos I"


def build(rows, start, end, aggregation=Aggregation.NONE, data_types=None):
    return build_dataset(
        clean_rows(rows),
        start=start,
        end=end,
        data_types=data_types or [],
        aggregation=aggregation,
        station_name=STATION_NAME,
        station_tz=SOUTH_SHETLANDS_TZ,
    )


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


def madrid(*args: int) -> datetime:
    return localize(datetime(*args), MADRID)


def align(start, end, aggregation):
    return align_to_periods(start, end, aggregation, SOUTH_SHETLANDS_TZ)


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


def test_rows_that_are_not_objects_are_dropped() -> None:
    rows = [*make_rows(utc(2024, 1, 15), 2), "garbage", None, 42, ["x"]]

    assert len(clean_rows(rows)) == 2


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
    assert record["Speed samples"] == 6
    assert record["Datetime"] == "2024-01-15T01:00:00+01:00"


def test_samples_count_only_valid_measurements() -> None:
    # Like Gabriel de Castilla in winter: the rows exist, but most come as "NaN".
    rows = make_rows(utc(2024, 7, 15), 6, vel="NaN")
    rows[0]["vel"], rows[3]["vel"] = 4.0, 8.0

    [record] = build(rows, utc(2024, 7, 15), utc(2024, 7, 16), Aggregation.HOURLY)

    assert record["Speed (m/s)"] == 6.0
    assert record["Speed samples"] == 2


def test_each_data_type_has_its_own_count() -> None:
    rows = make_rows(utc(2024, 1, 15), 6)
    rows[2]["temp"] = "NaN"

    [record] = build(rows, utc(2024, 1, 15), utc(2024, 1, 16), Aggregation.HOURLY)

    assert record["Temperature samples"] == 5
    assert record["Speed samples"] == 6


def test_data_type_without_valid_values_is_null_with_zero_samples() -> None:
    rows = make_rows(utc(2024, 1, 15), 6, vel="NaN")

    [record] = build(rows, utc(2024, 1, 15), utc(2024, 1, 16), Aggregation.HOURLY)

    assert record["Speed (m/s)"] is None
    assert record["Speed samples"] == 0
    assert record["Temperature samples"] == 6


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


# --- Complete periods: align_to_periods ------------------------------------------------


def test_no_aggregation_keeps_the_range() -> None:
    start, end = madrid(2024, 1, 15, 10, 20), madrid(2024, 1, 15, 11, 40)

    assert align(start, end, Aggregation.NONE) == (start, end)


def test_madrid_dates_become_the_same_station_days() -> None:
    # Madrid 00:00 = 20:00 of the day before at the station: nearest midnight is the next.
    start, end = align(madrid(2024, 1, 15), madrid(2024, 1, 17), Aggregation.DAILY)

    # 00:00 at the station (UTC-3) = 03:00 UTC.
    assert (start, end) == (utc(2024, 1, 15, 3), utc(2024, 1, 17, 3))


def test_madrid_months_become_the_same_station_months() -> None:
    # The end is in summer time in Madrid (+02:00): 00:00 = 19:00 of 31 March at the station.
    start, end = align(madrid(2024, 1, 1), madrid(2024, 4, 1), Aggregation.MONTHLY)

    assert (start, end) == (utc(2024, 1, 1, 3), utc(2024, 4, 1, 3))


def test_a_month_is_kept_only_if_its_middle_is_in_the_range() -> None:
    # 20 Jan -> 10 Mar: the middles of January and of March are outside.
    start, end = align(madrid(2024, 1, 20), madrid(2024, 3, 10), Aggregation.MONTHLY)

    assert (start, end) == (utc(2024, 2, 1, 3), utc(2024, 3, 1, 3))


def test_hourly_rounds_to_the_nearest_hour_forward_in_the_middle() -> None:
    start, end = align(utc(2024, 1, 15, 10, 20), utc(2024, 1, 15, 12, 30), Aggregation.HOURLY)

    assert (start, end) == (utc(2024, 1, 15, 10), utc(2024, 1, 15, 13))


def test_too_short_range_becomes_empty() -> None:
    # Madrid 10:00-12:00 = 06:00-08:00 at the station: it does not reach noon.
    start, end = align(madrid(2024, 1, 15, 10), madrid(2024, 1, 15, 12), Aggregation.DAILY)

    assert start == end


def test_a_day_is_kept_only_if_the_range_covers_its_middle() -> None:
    def at_station(day: int, hour: int) -> datetime:
        return datetime(2024, 1, day, hour, tzinfo=SOUTH_SHETLANDS_TZ)

    around_noon = align(at_station(15, 10), at_station(15, 13), Aggregation.DAILY)
    afternoon = align(at_station(15, 14), at_station(15, 23), Aggregation.DAILY)
    # 22 hours, but 11 in each day: neither noon is inside.
    over_two_days = align(at_station(15, 13), at_station(16, 11), Aggregation.DAILY)

    assert around_noon == (utc(2024, 1, 15, 3), utc(2024, 1, 16, 3))  # the whole day
    assert afternoon[0] == afternoon[1]
    assert over_two_days[0] == over_two_days[1]


def test_aligned_range_gives_complete_daily_buckets() -> None:
    start, end = align(madrid(2024, 1, 15), madrid(2024, 1, 17), Aggregation.DAILY)
    rows = make_rows(utc(2024, 1, 14), 4 * 144)  # data from 14 to 18 January

    records = build(rows, start, end, Aggregation.DAILY)

    assert [r["Datetime"] for r in records] == [
        "2024-01-15T04:00:00+01:00",
        "2024-01-16T04:00:00+01:00",
    ]
    assert [r["Speed samples"] for r in records] == [144, 144]  # complete days


def test_old_station_dst_day_without_midnight() -> None:
    # Before 2016 the station changed its clock. On 2014-09-07 it jumped from 00:00 (-04)
    # to 01:00 (-03), so that day starts at 01:00 (= 04:00 UTC) and lasts 23 hours.
    # If our boundary did not match the buckets of pandas, a partial bucket would appear.
    start, end = align(utc(2014, 9, 7, 2), utc(2014, 9, 8, 12), Aggregation.DAILY)
    rows = make_rows(utc(2014, 9, 5), 4 * 144)

    records = build(rows, start, end, Aggregation.DAILY)

    assert (start, end) == (utc(2014, 9, 7, 4), utc(2014, 9, 8, 3))
    assert len(records) == 1
    assert records[0]["Speed samples"] == 23 * 6  # the whole 23-hour day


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
