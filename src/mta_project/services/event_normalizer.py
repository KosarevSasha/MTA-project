"""Deterministic comparison of operational event payloads (E4, API v1)."""

import hashlib
import json
import math
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from mta_project.time_utils import to_db_time


class Comparison(StrEnum):
    IDENTICAL = "IDENTICAL"
    CONFLICT = "CONFLICT"
    UNCOMPARABLE = "UNCOMPARABLE"


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError(f"Non-finite JSON number: {value}")


def _checked_float(token: str) -> float:
    value = float(token)
    try:
        exact = math.isfinite(value) and Decimal(token) == Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError("JSON number exceeds supported precision") from error
    if not exact:
        raise ValueError("JSON number exceeds supported precision")
    return value


def validate_time_text(value):
    # v1 timestamps are calendar strings, not numeric Unix timestamps.
    if not isinstance(value, str):
        raise TypeError("Event time must be an ISO timestamp string")
    match = re.fullmatch(
        r"\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}:\d{2}"
        r"(?:[.,](\d+))?(?:Z|z|[+-]\d{2}:\d{2})", value
    )
    if match is None:
        raise ValueError("Event time must include timezone and seconds")
    fraction = match.group(1) or ""
    if fraction[6:].strip("0"):
        raise ValueError("Event time exceeds microsecond precision")


def validate_wire_json(raw: bytes, *, heartbeat: bool = False):
    document = json.loads(raw, object_pairs_hook=_unique_object,
                          parse_constant=_reject_constant, parse_float=_checked_float)
    if not isinstance(document, dict):
        raise TypeError("Event must be an object")
    allowed = {"device_id", "state", "active_error"} if heartbeat else {
        "event_id", "device_id", "event_type", "session_id", "created_at", "data",
    }
    if document.keys() - allowed:
        raise ValueError("Unexpected envelope fields")
    if not heartbeat:
        validate_time_text(document.get("created_at"))


def parse_json(raw: str | bytes):
    return json.loads(raw, object_pairs_hook=_unique_object, parse_constant=_reject_constant)


def canonical_json(value) -> str:
    """Preserve JSON types and array order; ignore object key order."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False)


def canonical_v1(event_id: str, device_id: str, event_type: str,
                 session_id: str | None, created_at: datetime, data: dict) -> str:
    if created_at.tzinfo is None or created_at.utcoffset() is None:
        raise ValueError("Event time must include timezone")
    if not isinstance(data, dict):
        raise TypeError("Event data must be an object")
    return canonical_json({
        "api_version": 1,
        "event_id": event_id,
        "device_id": device_id,
        "event_type": event_type,
        "session_id": session_id,
        "created_at": to_db_time(created_at),
        "data": data,
    })


def fingerprint(payload: str) -> str:
    return hashlib.sha256(payload.encode("ascii")).hexdigest()


def canonical_stored_v1(stored) -> str:
    validate_time_text(stored["created_at"])
    return canonical_v1(
        stored["event_id"], stored["device_id"], stored["event_type"],
        stored["session_id"], datetime.fromisoformat(stored["created_at"]),
        json.loads(stored["data"], object_pairs_hook=_unique_object,
                   parse_constant=_reject_constant, parse_float=_checked_float),
    )


def compare_v1(incoming: str, stored) -> Comparison:
    """Compare the parsed v1 contract against the immutable SQLite row."""
    try:
        original = canonical_stored_v1(stored)
    except (ValueError, TypeError, OverflowError, RecursionError):
        return Comparison.UNCOMPARABLE
    return Comparison.IDENTICAL if incoming == original else Comparison.CONFLICT
