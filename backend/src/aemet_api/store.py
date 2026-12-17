"""SQLite cache of AEMET measurements (Part 2).

Two tables:
  * measurements: the clean 10-minute measurements, one row per station and UTC instant.
  * downloaded_days: which UTC days we already asked AEMET for, and when. A day with no
    measurements but a row here is a gap at AEMET when we asked, not something missing in
    the cache (AEMET may still publish it later: see service.CachePolicy).

Good practices applied here:
  * WAL mode: readers do not block the writer and the writer does not block readers.
  * One short-lived connection per operation: sqlite3 connections must not be shared
    between threads, and FastAPI serves requests from a thread pool. Opening one is cheap.
  * Plus one idle connection kept open while the app runs: when the last connection to a
    WAL database closes, SQLite copies the WAL into the database and deletes it, which
    forces slow writes to disk. Without this, that would happen after almost every
    operation (measured: ~180 ms instead of ~30 ms per operation on a slow disk).
  * Busy timeout: wait up to 5 s for another writer instead of failing at once.
  * Parameterised queries only (no string formatting with values).
  * Idempotent writes (INSERT ... ON CONFLICT DO UPDATE): saving the same day twice is safe.
  * One transaction per download: measurements and the downloaded days are saved together.
  * No extra index: every query filters by station and a time range, which is exactly the
    primary key. WITHOUT ROWID stores each table ordered by that key.

Times are stored as UTC text in one fixed format ("2024-01-15T00:10:00Z"), so text order is
time order, and the database is easy to read with the sqlite3 command line.
"""

import math
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, date, datetime

import pandas as pd

TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
COLUMNS = ["temp", "pres", "vel"]  # same columns as processing.clean_rows

_SCHEMA = """
CREATE TABLE IF NOT EXISTS measurements (
    station TEXT NOT NULL,  -- AEMET station id, e.g. '89064'
    time    TEXT NOT NULL,  -- UTC instant, e.g. '2024-01-15T00:10:00Z'
    temp    REAL,           -- NULL when AEMET had no valid value ("NaN")
    pres    REAL,
    vel     REAL,
    PRIMARY KEY (station, time)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS downloaded_days (
    station       TEXT NOT NULL,  -- AEMET station id
    day           TEXT NOT NULL,  -- UTC day, e.g. '2024-01-15'
    downloaded_at TEXT NOT NULL,  -- UTC instant of the last download of this day
    PRIMARY KEY (station, day)
) WITHOUT ROWID;
"""

_UPSERT_MEASUREMENT = """
INSERT INTO measurements (station, time, temp, pres, vel) VALUES (?, ?, ?, ?, ?)
ON CONFLICT (station, time) DO UPDATE SET
    temp = excluded.temp, pres = excluded.pres, vel = excluded.vel
"""

_UPSERT_DAY = """
INSERT INTO downloaded_days (station, day, downloaded_at) VALUES (?, ?, ?)
ON CONFLICT (station, day) DO UPDATE SET downloaded_at = excluded.downloaded_at
"""

# Each downloaded day with the number of measurements stored for it. The count reads a
# range of the measurements primary key: from 00:00 of the day to 00:00 of the next one.
_DOWNLOADS = """
SELECT d.day, d.downloaded_at, (
    SELECT COUNT(*) FROM measurements AS m
    WHERE m.station = d.station
      AND m.time >= d.day || 'T00:00:00Z'
      AND m.time < date(d.day, '+1 day') || 'T00:00:00Z'
)
FROM downloaded_days AS d
WHERE d.station = ? AND d.day BETWEEN ? AND ?
"""


@dataclass(frozen=True)
class Download:
    """The last download of one UTC day."""

    at: datetime  # when we asked AEMET (UTC)
    measurements: int  # measurements stored for that day; 0 if AEMET had none


class MeasurementStore:
    def __init__(self, path: str) -> None:
        self._path = path
        self._keep_open: sqlite3.Connection | None = None

    def initialize(self) -> None:
        """Create the tables if needed and turn on WAL mode. Called once at start-up."""
        with closing(self._connect()) as conn:
            # WAL is stored in the database file: it stays on for every later connection.
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(_SCHEMA)
        # The idle connection (see the module docstring). It is never used for queries
        # after this read, which is what makes SQLite count it as an open reader.
        self._keep_open = sqlite3.connect(self._path, check_same_thread=False)
        self._keep_open.execute("SELECT 1 FROM downloaded_days LIMIT 1").fetchall()

    def close(self) -> None:
        """Close the idle connection. Called once at shutdown."""
        if self._keep_open is not None:
            self._keep_open.close()
            self._keep_open = None

    def check(self) -> None:
        """Raise sqlite3.Error if the database cannot be read (used by /health/ready)."""
        with closing(self._connect()) as conn:
            conn.execute("SELECT 1 FROM downloaded_days LIMIT 1").fetchall()

    def save(
        self,
        station_id: str,
        measurements: pd.DataFrame,
        days: list[date],
        downloaded_at: datetime,
    ) -> None:
        """Store clean measurements and mark `days` as downloaded, in one transaction.

        `measurements` has the shape of processing.clean_rows: UTC index and COLUMNS.
        """
        rows = [
            (station_id, _to_text(row.Index), *(_to_sql(getattr(row, col)) for col in COLUMNS))
            for row in measurements.itertuples()
        ]
        days_rows = [(station_id, day.isoformat(), _to_text(downloaded_at)) for day in days]
        with closing(self._connect()) as conn:
            with conn:  # commits at the end, or rolls back everything on an error
                conn.executemany(_UPSERT_MEASUREMENT, rows)
                conn.executemany(_UPSERT_DAY, days_rows)

    def read(self, station_id: str, start: datetime, end: datetime) -> pd.DataFrame:
        """Measurements between `start` and `end`, both included, at whole seconds.

        Same shape as processing.clean_rows. The caller applies the exact [start, end).
        """
        query = (
            "SELECT time, temp, pres, vel FROM measurements "
            "WHERE station = ? AND time BETWEEN ? AND ? ORDER BY time"
        )
        with closing(self._connect()) as conn:
            df = pd.read_sql_query(query, conn, params=(station_id, _to_text(start), _to_text(end)))
        times = pd.to_datetime(df.pop("time"), utc=True, format=TIME_FORMAT)
        df.index = pd.DatetimeIndex(times, name="time")
        return df[COLUMNS].astype(float)  # NULL -> NaN

    def latest(self, station_id: str, start: datetime, end: datetime) -> datetime | None:
        """The newest measurement in [start, end) with at least one valid value, if any."""
        query = (
            "SELECT MAX(time) FROM measurements WHERE station = ? AND time >= ? AND time < ? "
            "AND (temp IS NOT NULL OR pres IS NOT NULL OR vel IS NOT NULL)"
        )
        params = (station_id, _to_text(start), _to_text(end))
        with closing(self._connect()) as conn:
            (newest,) = conn.execute(query, params).fetchone()
        return _from_text(newest) if newest else None

    def downloads(self, station_id: str, days: list[date]) -> dict[date, Download]:
        """The last download of each of `days`. Days never downloaded are absent."""
        if not days:
            return {}
        params = (station_id, min(days).isoformat(), max(days).isoformat())
        with closing(self._connect()) as conn:
            found = conn.execute(_DOWNLOADS, params).fetchall()
        wanted = set(days)
        downloads = {
            date.fromisoformat(day): Download(_from_text(at), count) for day, at, count in found
        }
        return {day: download for day, download in downloads.items() if day in wanted}

    def _connect(self) -> sqlite3.Connection:
        # timeout = busy timeout: wait for another writer instead of "database is locked".
        conn = sqlite3.connect(self._path, timeout=5.0)
        # With WAL, NORMAL is safe against corruption and much faster than FULL; a power
        # cut could lose the last download, which a cache can simply download again.
        conn.execute("PRAGMA synchronous = NORMAL")
        return conn


def _to_text(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime(TIME_FORMAT)


def _from_text(text: str) -> datetime:
    return datetime.strptime(text, TIME_FORMAT).replace(tzinfo=UTC)


def _to_sql(value: float) -> float | None:
    return None if value is None or math.isnan(value) else float(value)
