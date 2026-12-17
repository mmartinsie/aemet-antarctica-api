"""Tests for the SQLite store, on a temporary database file."""

import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime

import pytest
from factories import make_rows

from aemet_api.processing import clean_rows
from aemet_api.store import Download, MeasurementStore

JCI, GDC = "89064", "89070"
DAY = date(2024, 1, 15)


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


def test_initialize_turns_on_wal_and_can_run_twice(tmp_path) -> None:
    path = str(tmp_path / "cache.sqlite3")
    store = MeasurementStore(path)

    store.initialize()
    store.initialize()  # every start-up runs it: it must not fail on an existing database

    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_save_and_read_back(store) -> None:
    rows = make_rows(utc(2024, 1, 15), 3, temp="NaN")
    store.save(JCI, clean_rows(rows), [DAY], downloaded_at=utc(2024, 1, 20))

    df = store.read(JCI, utc(2024, 1, 15), utc(2024, 1, 16))

    assert list(df.index) == [
        utc(2024, 1, 15, 0, 0),
        utc(2024, 1, 15, 0, 10),
        utc(2024, 1, 15, 0, 20),
    ]
    assert df["temp"].isna().all()  # "NaN" from AEMET -> NULL in SQLite -> NaN again
    assert (df["pres"] == 980.0).all()


def test_saving_again_updates_instead_of_duplicating(store) -> None:
    rows = make_rows(utc(2024, 1, 15), 2)
    store.save(JCI, clean_rows(rows), [DAY], downloaded_at=utc(2024, 1, 15, 12))
    rows[0]["vel"] = 9.0  # AEMET corrected a value
    store.save(JCI, clean_rows(rows), [DAY], downloaded_at=utc(2024, 1, 15, 18))

    df = store.read(JCI, utc(2024, 1, 15), utc(2024, 1, 16))

    assert len(df) == 2
    assert df["vel"].iloc[0] == 9.0
    assert store.downloads(JCI, [DAY]) == {DAY: Download(utc(2024, 1, 15, 18), 2)}


def test_read_filters_by_station_and_time(store) -> None:
    for station in (JCI, GDC):
        rows = make_rows(utc(2024, 1, 15), 144)
        store.save(station, clean_rows(rows), [DAY], downloaded_at=utc(2024, 1, 20))

    df = store.read(JCI, utc(2024, 1, 15, 1), utc(2024, 1, 15, 2))

    # 01:00 to 02:00, both ends included: the service applies the exact [start, end).
    assert len(df) == 7


def test_a_downloaded_day_without_data_is_remembered(store) -> None:
    # AEMET had nothing for that day: the cache must know it already asked.
    store.save(JCI, clean_rows([]), [DAY], downloaded_at=utc(2024, 1, 20))

    downloads = store.downloads(JCI, [date(2024, 1, 14), DAY])

    assert downloads == {DAY: Download(utc(2024, 1, 20), 0)}
    assert store.read(JCI, utc(2024, 1, 15), utc(2024, 1, 16)).empty


def test_downloads_count_the_measurements_of_each_day(store) -> None:
    # From 23:50 on the 14th to 00:10 on the 16th: 1 + 144 + 2 measurements.
    rows = make_rows(utc(2024, 1, 14, 23, 50), 147)
    days = [date(2024, 1, 14), DAY, date(2024, 1, 16)]
    store.save(JCI, clean_rows(rows), days, downloaded_at=utc(2024, 1, 20))
    store.save(GDC, clean_rows(make_rows(utc(2024, 1, 15), 10)), [DAY], utc(2024, 1, 20))

    counts = {day: download.measurements for day, download in store.downloads(JCI, days).items()}

    assert counts == {date(2024, 1, 14): 1, DAY: 144, date(2024, 1, 16): 2}  # GdC not counted


def test_latest_is_the_newest_row_with_a_valid_value(store) -> None:
    rows = make_rows(utc(2024, 1, 15), 3) + make_rows(  # valid at 00:00, 00:10 and 00:20...
        utc(2024, 1, 15, 0, 30), 2, temp="NaN", pres="NaN", vel="NaN"
    )  # ...then two rows without any valid value
    store.save(JCI, clean_rows(rows), [DAY], downloaded_at=utc(2024, 1, 20))
    store.save(GDC, clean_rows(make_rows(utc(2024, 1, 15, 5), 1)), [DAY], utc(2024, 1, 20))

    assert store.latest(JCI, utc(2024, 1, 15), utc(2024, 1, 16)) == utc(2024, 1, 15, 0, 20)
    assert store.latest(JCI, utc(2024, 1, 15, 0, 20), utc(2024, 1, 15, 0, 20)) is None  # empty
    assert store.latest(JCI, utc(2024, 2, 1), utc(2024, 3, 1)) is None


def test_check_fails_when_the_schema_is_missing(tmp_path) -> None:
    store = MeasurementStore(str(tmp_path / "never-initialized.sqlite3"))

    with pytest.raises(sqlite3.Error):
        store.check()
