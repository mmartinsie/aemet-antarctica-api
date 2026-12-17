"""From raw AEMET rows to the output dataset: clean, filter, aggregate, format.

Pure functions: no HTTP, no database. That makes this, the most delicate part of the
service, easy to test with small hand-made inputs.

Facts about the source data, checked with real calls (December 2026):
* "fhora" is in UTC with a "Z" suffix, e.g. "2024-01-15T00:10:00Z".
* Missing values come as the *string* "NaN", not as null.
* Rows can arrive out of order (the last instant of the range came first).
* The range is inclusive at both ends: one day returns 145 rows (144 + 1).
* Fields differ between stations (some are absent in Gabriel de Castilla).
"""

import logging
from collections.abc import Iterable
from datetime import datetime, tzinfo
from enum import StrEnum
from typing import Any

import pandas as pd

from aemet_api.timezones import MADRID

logger = logging.getLogger(__name__)


class DataType(StrEnum):
    TEMPERATURE = "temperature"
    PRESSURE = "pressure"
    SPEED = "speed"


class Aggregation(StrEnum):
    NONE = "none"
    HOURLY = "hourly"
    DAILY = "daily"
    MONTHLY = "monthly"


# Source field -> output field (requirement 7).
SOURCE_FIELDS: dict[DataType, str] = {
    DataType.TEMPERATURE: "temp",
    DataType.PRESSURE: "pres",
    DataType.SPEED: "vel",
}
OUTPUT_FIELDS: dict[DataType, str] = {
    DataType.TEMPERATURE: "Temperature (ºC)",
    DataType.PRESSURE: "Pressure (hpa)",
    DataType.SPEED: "Speed (m/s)",
}
# Aggregated rows only: how many valid 10-minute measurements are behind each mean.
SAMPLE_FIELDS: dict[DataType, str] = {
    DataType.TEMPERATURE: "Temperature samples",
    DataType.PRESSURE: "Pressure samples",
    DataType.SPEED: "Speed samples",
}
_SAMPLES_SUFFIX = "_samples"  # internal column with the count, e.g. "temp_samples"

# pandas resample rules for the station's calendar. "MS" = month start, so each bucket is
# labelled by its first day.
_RESAMPLE_RULES = {Aggregation.DAILY: "1D", Aggregation.MONTHLY: "MS"}


def clean_rows(rows: Iterable[dict[str, Any]]) -> pd.DataFrame:
    """Raw rows -> DataFrame indexed by UTC time, numeric columns, sorted, no duplicates.

    Columns: the three source fields ("temp", "pres", "vel").
    Bad values become NaN; rows with an unreadable timestamp are dropped.
    """
    columns = list(SOURCE_FIELDS.values())
    rows = list(rows)
    records = [row for row in rows if isinstance(row, dict)]
    if len(records) < len(rows):
        logger.warning("Dropped %d rows that are not JSON objects", len(rows) - len(records))

    df = pd.DataFrame(records)
    if df.empty or "fhora" not in df.columns:
        return pd.DataFrame(columns=columns, index=pd.DatetimeIndex([], tz="UTC", name="time"))

    df["time"] = pd.to_datetime(df["fhora"], utc=True, errors="coerce", format="ISO8601")
    bad_times = int(df["time"].isna().sum())
    if bad_times:
        logger.warning("Dropped %d rows with an unreadable timestamp", bad_times)
    df = df.dropna(subset=["time"])

    # Missing columns (a station without a sensor) become all-NaN instead of failing.
    for field in SOURCE_FIELDS.values():
        if field not in df.columns:
            df[field] = float("nan")
        # "NaN" strings, empty strings or garbage -> real NaN.
        df[field] = pd.to_numeric(df[field], errors="coerce")

    duplicates = int(df.duplicated(subset="time").sum())
    if duplicates:
        logger.warning("Dropped %d duplicated timestamps (kept the last one)", duplicates)
    df = df.drop_duplicates(subset="time", keep="last")

    return df.set_index("time").sort_index()[columns]


def align_to_periods(
    start: datetime, end: datetime, aggregation: Aggregation, station_tz: tzinfo
) -> tuple[datetime, datetime]:
    """Move both ends of [start, end) to the nearest boundary of the aggregation periods.

    With an aggregation, every output row must be a complete period of the station (an
    hour, or a day or month of its local calendar), so that all the means are comparable.
    Each end moves to the nearest boundary (forward when exactly in the middle). Put
    another way, a period is kept when the requested range covers its middle: 3 hours
    around noon at the station keep that whole day, 9 hours in the afternoon keep none.

    Example: 2024-01-15 00:00 -> 2024-01-17 00:00 in Madrid, daily, becomes the station
    days 15 and 16 (00:00 at the station = 04:00 in Madrid in winter).

    Without aggregation the range does not change. Otherwise the result is in UTC and
    can be empty (start == end) when the range is too short: the caller decides.
    """
    if aggregation is Aggregation.NONE:
        return start, end
    return (
        _nearest_boundary(start, aggregation, station_tz),
        _nearest_boundary(end, aggregation, station_tz),
    )


def _nearest_boundary(instant: datetime, aggregation: Aggregation, tz: tzinfo) -> datetime:
    ts = pd.Timestamp(instant)
    previous, following = _period_around(ts, aggregation, tz)
    nearest = previous if ts - previous < following - ts else following
    return nearest.tz_convert("UTC").to_pydatetime()


def _period_around(
    ts: pd.Timestamp, aggregation: Aggregation, tz: tzinfo
) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Start and end of the aggregation period that contains `ts`."""
    if aggregation is Aggregation.HOURLY:
        # The station's offset is a whole number of hours, so its hours are UTC hours.
        start = ts.tz_convert("UTC").floor("h")
        return start, start + pd.Timedelta(hours=1)

    # Days and months start at local midnight. We work on the wall clock and then attach
    # the zone, like pandas' resample does: a midnight skipped by a DST change (Palmer,
    # before 2016) moves to the first valid time, 01:00.
    midnight = ts.tz_convert(tz).tz_localize(None).normalize()
    if aggregation is Aggregation.MONTHLY:
        midnight = midnight.replace(day=1)
        following = midnight + pd.DateOffset(months=1)
    else:
        following = midnight + pd.Timedelta(days=1)
    return _at_station(midnight, tz), _at_station(following, tz)


def _at_station(wall_clock: pd.Timestamp, tz: tzinfo) -> pd.Timestamp:
    return wall_clock.tz_localize(tz, ambiguous=True, nonexistent="shift_forward")


def build_dataset(
    measurements: pd.DataFrame,
    *,
    start: datetime,
    end: datetime,
    data_types: list[DataType],
    aggregation: Aggregation,
    station_name: str,
    station_tz: tzinfo,
    output_tz: tzinfo = MADRID,
) -> list[dict[str, Any]]:
    """Build the output records for the API.

    * `measurements` are clean: the shape returned by `clean_rows` (and by the cache).
    * "Station" is our business name for the station (`station_name`), not AEMET's
      "nombre": that is an internal label in free text ("JCI Estacion meteorologica")
      that could come as "NaN", empty or missing, like the measurements.
    * Keeps measurements in the half-open interval [start, end): an instant that ends
      one request starts the next one, so it is never counted twice.
    * `data_types` empty means all three (requirement 5f).
    * Hourly buckets are the same in any zone with whole-hour offsets. Daily and
      monthly buckets follow the station's local calendar (requirement 5e). For
      complete buckets, pass a range aligned with `align_to_periods`.
    * Aggregated rows also say how many valid measurements are behind each mean
      ("Temperature samples", ...): 144 in a full day, far fewer at Gabriel de Castilla
      in winter, where most rows come as "NaN".
    * Every "Datetime" is shown in Europe/Madrid with its offset (requirement 8).
    """
    selected = data_types or list(DataType)
    source_cols = [SOURCE_FIELDS[t] for t in selected]

    df = measurements[(measurements.index >= start) & (measurements.index < end)]
    if df.empty:
        return []

    values = df[source_cols]

    with_samples = aggregation is not Aggregation.NONE
    if with_samples:
        values = _aggregate(values, aggregation, station_tz)

    values = values.tz_convert(output_tz)
    return [
        _to_record(ts, row, station_name, selected, with_samples) for ts, row in values.iterrows()
    ]


def _aggregate(values: pd.DataFrame, aggregation: Aggregation, tz: tzinfo) -> pd.DataFrame:
    """Per period and column: the mean of the valid measurements and how many there are.

    `values` is indexed by UTC time. The result has the same columns ("temp", ...) with
    the means, plus one count column for each ("temp_samples", ...).
    """
    if aggregation is Aggregation.HOURLY:
        # The station's offset is a whole number of hours, so its hours are UTC hours.
        groups = values.resample("1h")
    else:
        # Group on the station's wall clock: a day is its calendar day, even when a DST
        # change makes it 23 or 25 hours long (Palmer, before 2016). Grouping on the
        # zone-aware index fails when a day starts at a midnight that DST skipped.
        wall_clock = values.tz_convert(tz).tz_localize(None)
        groups = wall_clock.resample(_RESAMPLE_RULES[aggregation])

    # count() is the number of non-NaN values: the measurements behind each mean.
    result = groups.mean().join(groups.count().add_suffix(_SAMPLES_SUFFIX))
    if aggregation is not Aggregation.HOURLY:
        result.index = result.index.tz_localize(tz, ambiguous=True, nonexistent="shift_forward")

    # A bucket with no valid measurement at all is a gap, not a value: drop it.
    return result.dropna(how="all", subset=list(values.columns))


def _to_record(
    ts: pd.Timestamp, row: pd.Series, station: str, selected: list[DataType], with_samples: bool
) -> dict[str, Any]:
    record: dict[str, Any] = {"Station": station, "Datetime": ts.isoformat()}
    for data_type in selected:
        source = SOURCE_FIELDS[data_type]
        value = row[source]
        # NaN is not valid JSON: send null. Round means to the source precision (+1).
        record[OUTPUT_FIELDS[data_type]] = None if pd.isna(value) else round(float(value), 2)
        if with_samples:
            record[SAMPLE_FIELDS[data_type]] = int(row[source + _SAMPLES_SUFFIX])
    return record
