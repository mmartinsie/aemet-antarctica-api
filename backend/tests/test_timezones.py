from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from aemet_api.timezones import MADRID, InvalidTimeError, localize, parse_timezone


@pytest.mark.parametrize(
    ("value", "expected_offset"),
    [
        ("+02:00", timedelta(hours=2)),
        ("-03:00", timedelta(hours=-3)),
        ("+05:30", timedelta(hours=5, minutes=30)),
    ],
)
def test_parse_offsets(value: str, expected_offset: timedelta) -> None:
    assert datetime(2024, 1, 1, tzinfo=parse_timezone(value)).utcoffset() == expected_offset


def test_parse_location() -> None:
    assert parse_timezone("Europe/Berlin") == ZoneInfo("Europe/Berlin")


@pytest.mark.parametrize("value", [None, "", "  "])
def test_default_is_madrid(value: str | None) -> None:
    assert parse_timezone(value) == MADRID


@pytest.mark.parametrize("value", ["Mars/Olympus", "+2", "+15:00", "UTC+2"])
def test_invalid_time_zone(value: str) -> None:
    with pytest.raises(InvalidTimeError):
        parse_timezone(value)


def test_localize_normal_time() -> None:
    result = localize(datetime(2024, 7, 1, 12, 0), MADRID)
    assert result.isoformat() == "2024-07-01T12:00:00+02:00"


def test_time_in_spring_gap_is_rejected() -> None:
    # 2024-03-31: Madrid jumps from 02:00 to 03:00, so 02:30 never happened.
    with pytest.raises(InvalidTimeError, match="does not exist"):
        localize(datetime(2024, 3, 31, 2, 30), MADRID)


def test_time_in_autumn_overlap_is_rejected() -> None:
    # 2024-10-27: Madrid goes back from 03:00 to 02:00, so 02:30 happens twice.
    with pytest.raises(InvalidTimeError, match="happens twice"):
        localize(datetime(2024, 10, 27, 2, 30), MADRID)


def test_offset_resolves_the_autumn_overlap() -> None:
    summer = localize(datetime(2024, 10, 27, 2, 30), parse_timezone("+02:00"))
    winter = localize(datetime(2024, 10, 27, 2, 30), parse_timezone("+01:00"))
    assert winter - summer == timedelta(hours=1)


def test_aware_datetime_is_rejected() -> None:
    with pytest.raises(InvalidTimeError):
        localize(datetime(2024, 1, 1, tzinfo=MADRID), MADRID)
