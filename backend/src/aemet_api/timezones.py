"""Turning the user's dates and time zone into exact instants.

The user sends naive datetimes ("2024-03-31T02:30:00") plus an optional location
("Europe/Berlin") or offset ("+02:00"). Two DST situations need care:

* A time that does not exist: when clocks jump forward (in Madrid, 2024-03-31
  02:00 -> 03:00), "02:30" never happened.
* A time that happens twice: when clocks go back (in Madrid, 2024-10-27
  03:00 -> 02:00), "02:30" happens once in summer time and once in winter time.

We reject both with a clear message instead of guessing. An offset ("+02:00") is
never ambiguous, so the error tells the user to send one.
"""

import re
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Output time zone of the service (requirement 8). Also the default for the user's
# input when no location is given: the users are in Madrid.
MADRID = ZoneInfo("Europe/Madrid")

_OFFSET_RE = re.compile(r"^(?P<sign>[+-])(?P<hours>\d{2}):(?P<minutes>\d{2})$")


class InvalidTimeError(ValueError):
    """The user's date and time zone do not describe exactly one instant."""


def parse_timezone(value: str | None) -> tzinfo:
    """Accept an IANA location ("Europe/Berlin") or a fixed offset ("+02:00")."""
    if value is None or value.strip() == "":
        return MADRID
    value = value.strip()

    match = _OFFSET_RE.match(value)
    if match:
        hours, minutes = int(match["hours"]), int(match["minutes"])
        if hours > 14 or minutes > 59:
            raise InvalidTimeError(f"Offset out of range: {value}")
        delta = timedelta(hours=hours, minutes=minutes)
        return timezone(delta if match["sign"] == "+" else -delta)

    try:
        return ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise InvalidTimeError(
            f"Unknown time zone '{value}'. Use a location like 'Europe/Madrid' "
            "or an offset like '+02:00'."
        ) from exc


def localize(naive: datetime, tz: tzinfo) -> datetime:
    """Attach a time zone to a naive datetime, refusing DST gaps and overlaps."""
    if naive.tzinfo is not None:
        raise InvalidTimeError("Expected a datetime without time zone information")

    # Python marks the two readings of a repeated time with fold=0 and fold=1.
    first = naive.replace(tzinfo=tz, fold=0)
    second = naive.replace(tzinfo=tz, fold=1)

    if first.utcoffset() != second.utcoffset():
        # Either a gap or an overlap. A round trip through UTC tells them apart:
        # a time inside a gap does not come back as the same wall-clock time.
        round_trip = first.astimezone(UTC).astimezone(tz).replace(tzinfo=None)
        if round_trip != naive:
            raise InvalidTimeError(
                f"{naive.isoformat()} does not exist in {tz} (clocks move forward). "
                "Choose another time."
            )
        raise InvalidTimeError(
            f"{naive.isoformat()} happens twice in {tz} (clocks go back). "
            "Send an offset instead of a location to say which one, e.g. '+02:00'."
        )
    return first
