"""Deterministic comparison of operational event payloads (E4, E7; API v1 and v2)."""

import hashlib
import json
import math
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from mta_project.services.event_sequence import SequenceMetadata
from mta_project.time_utils import format_calendar_time, parse_calendar_time, to_db_time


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


def validate_wire_json(raw: bytes, *, heartbeat: bool = False) -> str | None:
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
        value = document.get("created_at")
        validate_time_text(value)
        return value
    return None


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


def canonical_v2(
    event_id: str, device_id: str, event_type: str, session_id: str | None,
    created_at: datetime | None, data: dict, metadata: SequenceMetadata,
) -> str:
    """Internal v2 representation, preserving unknown occurrence time.

    A safe but noncanonical ID can be compared before format rejection (SE27).
    Authentication and business validation belong to the caller.
    """
    for value, maximum in ((device_id, 64), (event_id, 76)):
        if not isinstance(value, str) or re.fullmatch(r"[A-Za-z0-9_-]+", value) is None:
            raise ValueError("Invalid event identity")
        if len(value) > maximum:
            raise ValueError("Event identity exceeds supported length")
    if not isinstance(data, dict):
        raise TypeError("Event data must be an object")
    return canonical_json({
        "api_version": 2,
        "event_id": event_id,
        "device_id": device_id,
        "event_type": event_type,
        "session_id": session_id,
        "created_at": None if created_at is None else format_calendar_time(created_at),
        "data": data,
        "event_seq": metadata.event_seq,
        "boot_id": metadata.boot_id,
        "boot_seq": metadata.boot_seq,
        "uptime_ms": metadata.uptime_ms,
    })


def canonical_stored_v2(stored) -> str:
    if type(stored["api_version"]) is not int or stored["api_version"] != 2:
        raise ValueError("Expected stored v2 event")
    metadata = SequenceMetadata(
        stored["event_seq"], stored["boot_id"], stored["boot_seq"], stored["uptime_ms"],
    )
    if stored["event_id"] != metadata.event_id(stored["device_id"]):
        raise ValueError("Invalid stored event identity")
    occurrence = stored["created_at"]
    columns = stored.keys()
    if "device_time" in columns and stored["device_time"] != occurrence:
        raise ValueError("Inconsistent stored occurrence time")
    parsed = None if occurrence is None else parse_calendar_time(occurrence)
    return canonical_v2(
        stored["event_id"], stored["device_id"], stored["event_type"],
        stored["session_id"], parsed,
        json.loads(stored["data"], object_pairs_hook=_unique_object,
                   parse_constant=_reject_constant, parse_float=_checked_float),
        metadata,
    )


def compare_v2(incoming: str, stored) -> Comparison:
    """Compare a trusted canonical v2 payload against a stored row."""
    try:
        version = stored["api_version"]
        if type(version) is not int or version not in (1, 2):
            raise ValueError("Unknown stored protocol version")
        original = canonical_stored_v1(stored) if version == 1 else canonical_stored_v2(stored)
    except (ValueError, TypeError, OverflowError, RecursionError, KeyError, IndexError):
        return Comparison.UNCOMPARABLE
    return Comparison.IDENTICAL if incoming == original else Comparison.CONFLICT
