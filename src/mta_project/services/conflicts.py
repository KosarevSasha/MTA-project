"""Durable conflict registration, independent of commercial transactions."""

import sqlite3
from datetime import UTC, datetime

from mta_project.services.event_normalizer import (
    canonical_json,
    fingerprint,
    parse_json,
)
from mta_project.storage.operational import get_db_connection
from mta_project.time_utils import to_db_time

_TYPES = frozenset({"EVENT_ID_CONFLICT", "SESSION_CONFLICT", "EVENT_SEQUENCE_CONFLICT"})
_FIELDS = ("api_version", "event_id", "device_id", "event_type", "session_id", "created_at")
_DATA_FIELDS = {
    "LOAD": {"product_id", "quantity"},
    "UNLOAD": {"product_id", "quantity"},
    "SALE": {"product_id", "price", "payment", "dispense"},
    "ERROR_SET": {"error_code"},
    "ERROR_CLEAR": {"error_code"},
}


def _safe_payload(payload: str) -> tuple[str, bool]:
    event = parse_json(payload)
    if not isinstance(event, dict) or not isinstance(event.get("data"), dict):
        raise TypeError("Invalid canonical event")
    if canonical_json(event) != payload:
        raise ValueError("Expected canonical event")
    if event.get("api_version") != 1 or event.get("event_type") not in _DATA_FIELDS:
        raise ValueError("Unsupported conflict payload")
    safe = {key: event[key] for key in _FIELDS}
    data = {}
    for key in _DATA_FIELDS[event["event_type"]]:
        if key not in event["data"]:
            continue
        value = event["data"][key]
        if key in {"quantity", "price"}:
            if type(value) is int:
                data[key] = value
        elif key in {"payment", "dispense"}:
            if value == "SUCCESS":
                data[key] = value
        elif isinstance(value, str):
            data[key] = value
    safe["data"] = data
    complete = canonical_json(safe) == payload
    if not complete:
        safe["redacted"] = True
    return canonical_json(safe), complete


def _now() -> str:
    return to_db_time(datetime.now(UTC))


def _history(conn, conflict_id, old_status, now):
    conn.execute(
        "INSERT INTO event_conflict_history "
        "(conflict_id, old_status, new_status, changed_at, changed_by) "
        "VALUES (?, ?, 'OPEN', ?, 'SYSTEM')",
        (conflict_id, old_status, now),
    )


def register_conflict(conflict_type: str, original: str, incoming: str) -> int:
    """Return a conflict ID only after successful transaction completion.

    Inputs are canonical v1 events from the trusted comparison layer.
    Redacted payloads cannot be compared exactly after persistence and are
    intentionally never grouped. No credentials or raw request bodies accepted.
    """
    if conflict_type not in _TYPES:
        raise ValueError("Unknown conflict type")
    if original == incoming:
        raise ValueError("Identical events are not conflicts")
    original_safe, original_complete = _safe_payload(original)
    incoming_safe, incoming_complete = _safe_payload(incoming)
    source = parse_json(original_safe)
    event = parse_json(incoming_safe)
    identity = (
        event["device_id"], conflict_type, event["event_id"], source["event_id"],
        event["session_id"], original_safe, incoming_safe,
    )
    digest = fingerprint(canonical_json(identity))
    with get_db_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
        if version != 2:
            raise sqlite3.OperationalError("Conflict registry requires schema 2")
        now = _now()
        existing = None
        if original_complete and incoming_complete:
            existing = conn.execute(
                "SELECT conflict_id, status, last_seen_at FROM event_conflicts "
                "WHERE conflict_hash = ? AND device_id = ? AND conflict_type = ? "
                "AND event_id = ? AND original_event_id = ? AND session_id IS ? "
                "AND original_payload = ? AND incoming_payload = ? "
                "ORDER BY conflict_id LIMIT 1",
                (digest, *identity),
            ).fetchone()
        if existing is None:
            row = conn.execute(
                "INSERT INTO event_conflicts (device_id, conflict_type, event_id, "
                "original_event_id, session_id, original_payload, incoming_payload, "
                "conflict_hash, first_seen_at, last_seen_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING conflict_id",
                (*identity, digest, now, now),
            ).fetchone()
            conflict_id = row[0]
            _history(conn, conflict_id, None, now)
        else:
            conflict_id = existing["conflict_id"]
            now = max(now, existing["last_seen_at"])
            if existing["status"] == "RESOLVED":
                # Keep status history chronological even if system time regresses.
                latest = conn.execute(
                    "SELECT MAX(changed_at) FROM event_conflict_history WHERE conflict_id = ?",
                    (conflict_id,),
                ).fetchone()[0]
                now = max(now, latest or now)
                conn.execute(
                    "UPDATE event_conflicts SET status='OPEN', resolved_at=NULL, "
                    "resolved_by=NULL, resolution_note=NULL WHERE conflict_id=?",
                    (conflict_id,),
                )
                _history(conn, conflict_id, "RESOLVED", now)
            conn.execute(
                "UPDATE event_conflicts SET occurrence_count=occurrence_count+1, "
                "last_seen_at=? WHERE conflict_id=?",
                (now, conflict_id),
            )
    return conflict_id
