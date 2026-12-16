"""Helpers to build fake AEMET data for tests."""

from datetime import UTC, datetime, timedelta
from typing import Any

STATION_NAME = "JCI Estacion meteorologica"


def make_rows(start: datetime, count: int, **fixed: Any) -> list[dict[str, Any]]:
    """`count` rows every 10 minutes from `start` (UTC), shaped like AEMET's."""
    rows = []
    for i in range(count):
        row = {
            "identificacion": "89064",
            "nombre": STATION_NAME,
            "fhora": (start + timedelta(minutes=10 * i)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "temp": 1.0,
            "pres": 980.0,
            "vel": 5.0,
        }
        row.update(fixed)
        rows.append(row)
    return rows


def rows_between(start: datetime, end: datetime) -> list[dict[str, Any]]:
    """Rows like AEMET returns them: every 10 minutes, both ends included."""
    start, end = start.astimezone(UTC), end.astimezone(UTC)
    count = int((end - start) / timedelta(minutes=10)) + 1
    return make_rows(start, count)
