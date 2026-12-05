"""Conversions between application timestamps and SQLite UTC text."""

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
