"""Conversions between application timestamps and SQLite UTC text."""

import re
from datetime import UTC, datetime


def to_db_time(value):
    """Fixed-width UTC ISO 8601 text, so string order equals time order."""
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def from_db_time(value):
    if value is None:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


# Strict E8 helpers are separate from legacy display conversions.
_CALENDAR_TEXT = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt ][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:[.,]([0-9]+))?(Z|z|[+-][0-9]{2}:[0-9]{2})"
)


def parse_calendar_time(value: str) -> datetime:
    """Parse an explicit-offset calendar timestamp without losing precision."""
    if not isinstance(value, str):
        raise TypeError("Calendar time must be text")
    match = _CALENDAR_TEXT.fullmatch(value)
    if match is None:
        raise ValueError("Calendar time must include timezone and seconds")
    fraction, offset = match.groups()
    if int(value[11:13]) > 23:
        raise ValueError("Invalid calendar hour")
    if fraction and fraction[6:].strip("0"):
        raise ValueError("Calendar time exceeds microsecond precision")
    if offset not in ("Z", "z") and (int(offset[1:3]) > 23 or int(offset[4:6]) > 59):
        raise ValueError("Invalid calendar offset")
    # Normalize lowercase z explicitly, independently of parser version.
    if value.endswith("z"):
        value = value[:-1] + "Z"
    return datetime.fromisoformat(value).astimezone(UTC)


def format_calendar_time(value: datetime) -> str:
    """Serialize aware datetimes using fixed-width UTC, including early years."""
    if not isinstance(value, datetime):
        raise TypeError("Calendar time must be datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Calendar time must include timezone")
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def normalize_calendar_time(value: str | None) -> str | None:
    """Preserve unknown time; malformed non-null input is never unknown."""
    return None if value is None else format_calendar_time(parse_calendar_time(value))


def server_received_at() -> str:
    """Capture once per request; the caller owns persistence and retry semantics."""
    return format_calendar_time(datetime.now(UTC))


def compare_calendar_times(left: str | None, right: str | None) -> int | None:
    """Return -1/0/1 by actual instant, or None if either instant is unknown."""
    a = None if left is None else parse_calendar_time(left)
    b = None if right is None else parse_calendar_time(right)
    if a is None or b is None:
        return None
    return (a > b) - (a < b)


def nonregressing_time(previous: str | None, current: str) -> str:
    """Monotonic high-water timestamp for a single record, under caller lock."""
    now = parse_calendar_time(current)
    if previous is not None:
        now = max(parse_calendar_time(previous), now)
    return format_calendar_time(now)
