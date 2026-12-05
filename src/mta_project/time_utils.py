"""Conversions between application timestamps and SQLite UTC text."""

from datetime import datetime, timezone


def to_db_time(value):
    """Fixed-width UTC ISO 8601 text, so string order equals time order."""
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def from_db_time(value):
    if value is None:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed
