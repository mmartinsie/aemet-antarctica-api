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

# pandas resample rules. "MS" = month start, so each bucket is labelled by its first day.
_RESAMPLE_RULES = {Aggregation.HOURLY: "1h", Aggregation.DAILY: "1D", Aggregation.MONTHLY: "MS"}


def clean_rows(rows: Iterable[dict[str, Any]]) -> pd.DataFrame:
    """Raw rows -> DataFrame indexed by UTC time, numeric columns, sorted, no duplicates.

    Columns: the three source fields ("temp", "pres", "vel").
    Bad values become NaN; rows with an unreadable timestamp are dropped.
    """
    columns = list(SOURCE_FIELDS.values())
    df = pd.DataFrame(list(rows))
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


def build_dataset(
    rows: Iterable[dict[str, Any]],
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

    * "Station" is our business name for the station (`station_name`), not AEMET's
      "nombre": that is an internal label in free text ("JCI Estacion meteorologica")
      that could come as "NaN", empty or missing, like the measurements.
    * Keeps measurements in the half-open interval [start, end): an instant that ends
      one request starts the next one, so it is never counted twice.
    * `data_types` empty means all three (requirement 5f).
    * Hourly buckets are the same in any zone with whole-hour offsets. Daily and
      monthly buckets follow the station's local calendar (requirement 5e).
    * Every "Datetime" is shown in Europe/Madrid with its offset (requirement 8).
    """
    selected = data_types or list(DataType)
    source_cols = [SOURCE_FIELDS[t] for t in selected]

    df = clean_rows(rows)
    df = df[(df.index >= start) & (df.index < end)]
    if df.empty:
        return []

    values = df[source_cols]

    if aggregation is not Aggregation.NONE:
        local = values.tz_convert(station_tz)
        values = local.resample(_RESAMPLE_RULES[aggregation]).mean()
        # A bucket with no valid measurement at all is a gap, not a value: drop it.
        values = values.dropna(how="all")

    values = values.tz_convert(output_tz)
    return [_to_record(ts, row, station_name, selected) for ts, row in values.iterrows()]


def _to_record(
    ts: pd.Timestamp, row: pd.Series, station: str, selected: list[DataType]
) -> dict[str, Any]:
    record: dict[str, Any] = {"Station": station, "Datetime": ts.isoformat()}
    for data_type in selected:
        value = row[SOURCE_FIELDS[data_type]]
        # NaN is not valid JSON: send null. Round means to the source precision (+1).
        record[OUTPUT_FIELDS[data_type]] = None if pd.isna(value) else round(float(value), 2)
    return record
