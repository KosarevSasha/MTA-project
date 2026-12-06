"""Durable conflict registration, independent of commercial transactions."""

import sqlite3
from datetime import UTC, datetime

from mta_project.services.event_classifier import EventClassification, EventDecision
from mta_project.services.event_normalizer import (
    canonical_json,
    canonical_stored_v1,
    canonical_stored_v2,
    fingerprint,
    parse_json,
    validate_time_text,
)
from mta_project.services.event_sequence import SequenceMetadata
from mta_project.storage.operational import get_db_connection
from mta_project.time_utils import to_db_time
from mta_project.validation import (
    EVENT_DATA_FIELDS,
    configured_fault_codes,
    valid_identifier,
)

_TYPES = frozenset({"EVENT_ID_CONFLICT", "SESSION_CONFLICT", "EVENT_SEQUENCE_CONFLICT"})
_FIELDS = ("api_version", "event_id", "device_id", "event_type", "session_id", "created_at")


def _safe_payload(conn, payload: str) -> tuple[str, bool]:
    event = parse_json(payload)
    if not isinstance(event, dict) or not isinstance(event.get("data"), dict):
        raise TypeError("Invalid canonical event")
    if canonical_json(event) != payload:
        raise ValueError("Expected canonical event")
    version = event.get("api_version")
    if type(version) is not int or version not in (1, 2) or event.get("event_type") not in EVENT_DATA_FIELDS:
        raise ValueError("Unsupported conflict payload")
    safe = {key: event[key] for key in _FIELDS}
    if version == 2:
        metadata = SequenceMetadata(event["event_seq"], event["boot_id"], event["boot_seq"], event["uptime_ms"])
        safe.update(event_seq=metadata.event_seq, boot_id=metadata.boot_id,
                    boot_seq=metadata.boot_seq, uptime_ms=metadata.uptime_ms)
        validate_time_text(event["created_at"])
        if to_db_time(datetime.fromisoformat(event["created_at"])) != event["created_at"]:
            raise ValueError("Invalid canonical time")
    # Mandatory foreign-key identity cannot be replaced by a redacted alias.
    if not valid_identifier(event["device_id"], 64 if version == 2 else 32) or not valid_identifier(
        event["event_id"], 76 if version == 2 else 64,
    ):
        raise ValueError("Unsafe conflict identity")
    if not valid_identifier(event["session_id"], 64) and event["session_id"] is not None:
        safe["session_id"] = None
    data = {}
    for key in EVENT_DATA_FIELDS[event["event_type"]]:
        if key not in event["data"]:
            continue
        value = event["data"][key]
        if key in {"quantity", "price"}:
            if type(value) is int:
                data[key] = value
        elif key in {"payment", "dispense"}:
            if value == "SUCCESS":
                data[key] = value
        elif key == "product_id" and valid_identifier(value, 64):
            if conn.execute("SELECT 1 FROM products WHERE product_id=?", (value,)).fetchone():
                data[key] = value
        elif (
            key == "error_code"
            and valid_identifier(value, 64)
            and value in configured_fault_codes()
        ):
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


def _require_schema(conn):
    version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
    if version not in {2, 3, 4, 5, 6}:
        raise sqlite3.OperationalError("Conflict registry requires schema 2 or later supported version")


def register_conflict(conflict_type: str, original: str, incoming: str) -> int:
    """Return a conflict ID only after successful transaction completion.

    Inputs are canonical events from the trusted comparison layer.
    Redacted payloads cannot be compared exactly after persistence and are
    intentionally never grouped. No credentials or raw request bodies accepted.
    """
    if conflict_type not in _TYPES:
        raise ValueError("Unknown conflict type")
    if original == incoming:
        raise ValueError("Identical events are not conflicts")
    with get_db_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _require_schema(conn)
        original_safe, original_complete = _safe_payload(conn, original)
        incoming_safe, incoming_complete = _safe_payload(conn, incoming)
        source = parse_json(original_safe)
        event = parse_json(incoming_safe)
        if source["api_version"] == 2 or event["api_version"] == 2:
            _verify_v2_conflict(conn, conflict_type, original, incoming)
        identity = (
            event["device_id"], conflict_type, event["event_id"], source["event_id"],
            event["session_id"], original_safe, incoming_safe,
        )
        digest = fingerprint(canonical_json(identity))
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


class ConflictNotFound(LookupError):
    """The requested conflict does not exist."""


class InvalidConflictTransition(ValueError):
    """The current state does not permit the requested transition."""


def _find_conflict(conn, conflict_id: int):
    row = conn.execute(
        "SELECT c.*, (SELECT MAX(h.history_id) FROM event_conflict_history h "
        "WHERE h.conflict_id=c.conflict_id) AS latest_history_id "
        "FROM event_conflicts c WHERE c.conflict_id=?", (conflict_id,),
    ).fetchone()
    if row is None:
        raise ConflictNotFound("Conflict not found")
    return row


def get_conflict(conflict_id: int) -> dict:
    with get_db_connection() as conn:
        _require_schema(conn)
        return dict(_find_conflict(conn, conflict_id))


def list_conflicts(
    *, device_id: str | None = None, status: str | None = None,
    conflict_type: str | None = None, limit: int = 100, offset: int = 0,
) -> list[dict]:
    if status is not None and status not in {"OPEN", "UNDER_REVIEW", "RESOLVED"}:
        raise ValueError("Unknown conflict status")
    if conflict_type is not None and conflict_type not in _TYPES:
        raise ValueError("Unknown conflict type")
    if not 1 <= limit <= 500 or offset < 0:
        raise ValueError("Invalid pagination")
    with get_db_connection() as conn:
        _require_schema(conn)
        rows = conn.execute(
            "SELECT conflict_id, device_id, conflict_type, event_id, original_event_id, "
            "session_id, first_seen_at, last_seen_at, occurrence_count, status, "
            "resolved_at, resolved_by FROM event_conflicts "
            "WHERE (? IS NULL OR device_id=?) AND (? IS NULL OR status=?) "
            "AND (? IS NULL OR conflict_type=?) "
            "ORDER BY last_seen_at DESC, conflict_id DESC LIMIT ? OFFSET ?",
            (device_id, device_id, status, status, conflict_type, conflict_type, limit, offset),
        ).fetchall()
        return [dict(row) for row in rows]


def get_conflict_history(conflict_id: int) -> list[dict]:
    with get_db_connection() as conn:
        _require_schema(conn)
        conn.execute("BEGIN")
        _find_conflict(conn, conflict_id)
        rows = conn.execute(
            "SELECT * FROM event_conflict_history WHERE conflict_id=? ORDER BY history_id",
            (conflict_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def _transition(
    conflict_id: int, engineer: str, comment: str | None, target: str,
    *, expected_occurrence_count: int | None = None, expected_history_id: int | None = None,
) -> dict:
    engineer = engineer.strip()
    if not engineer or engineer.casefold() == "system":
        raise ValueError("Valid engineer identity required")
    comment = comment.strip() if comment is not None else None
    if target == "RESOLVED" and not comment:
        raise ValueError("Resolution note required")
    expected = "OPEN" if target == "UNDER_REVIEW" else "UNDER_REVIEW"
    with get_db_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _require_schema(conn)
        row = _find_conflict(conn, conflict_id)
        if row["status"] != expected:
            raise InvalidConflictTransition("Conflict status changed or transition forbidden")
        if target == "RESOLVED" and (
            row["occurrence_count"] != expected_occurrence_count
            or row["latest_history_id"] != expected_history_id
        ):
            raise InvalidConflictTransition("Conflict changed; refresh before resolving")
        latest = conn.execute(
            "SELECT MAX(changed_at) FROM event_conflict_history WHERE conflict_id=?",
            (conflict_id,),
        ).fetchone()[0]
        now = max(_now(), row["last_seen_at"], latest or row["last_seen_at"])
        if target == "RESOLVED":
            conn.execute(
                "UPDATE event_conflicts SET status=?, resolved_at=?, resolved_by=?, "
                "resolution_note=? WHERE conflict_id=?",
                (target, now, engineer, comment, conflict_id),
            )
        else:
            conn.execute(
                "UPDATE event_conflicts SET status=? WHERE conflict_id=?", (target, conflict_id),
            )
        conn.execute(
            "INSERT INTO event_conflict_history "
            "(conflict_id, old_status, new_status, changed_at, changed_by, comment) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (conflict_id, expected, target, now, engineer, comment),
        )
        result = dict(_find_conflict(conn, conflict_id))
    return result


def start_review(conflict_id: int, engineer: str, comment: str | None = None) -> dict:
    return _transition(conflict_id, engineer, comment, "UNDER_REVIEW")


def resolve_conflict(
    conflict_id: int, engineer: str, note: str,
    *, expected_occurrence_count: int, expected_history_id: int,
) -> dict:
    if type(expected_occurrence_count) is not int or expected_occurrence_count < 1:
        raise ValueError("Invalid expected occurrence count")
    if type(expected_history_id) is not int or expected_history_id < 1:
        raise ValueError("Invalid expected history ID")
    return _transition(
        conflict_id, engineer, note, "RESOLVED",
        expected_occurrence_count=expected_occurrence_count,
        expected_history_id=expected_history_id,
    )


def _verify_v2_conflict(conn, conflict_type: str, original: str, incoming: str):
    """Recheck the classification against durable history under the registry lock."""
    version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
    if version not in {5, 6}:
        raise sqlite3.OperationalError("V2 conflict registry requires schema 5")
    source = parse_json(original)
    event = parse_json(incoming)
    row = conn.execute("SELECT * FROM events WHERE event_id=?", (source["event_id"],)).fetchone()
    if row is None:
        raise ValueError("Conflict source unavailable")
    actual = canonical_stored_v2(row) if row["api_version"] == 2 else canonical_stored_v1(row)
    if actual != original:
        raise ValueError("Conflict source changed")
    if conflict_type == "EVENT_ID_CONFLICT":
        valid = source["event_id"] == event["event_id"]
    elif conflict_type == "EVENT_SEQUENCE_CONFLICT":
        valid = (
            source["api_version"] == event["api_version"] == 2
            and source["device_id"] == event["device_id"]
            and source["event_seq"] == event["event_seq"]
            and source["event_id"] != event["event_id"]
            and conn.execute("SELECT 1 FROM events WHERE event_id=?", (event["event_id"],)).fetchone() is None
        )
    elif conflict_type == "SESSION_CONFLICT":
        valid = (
            source["event_type"] == event["event_type"] == "SALE"
            and source["device_id"] == event["device_id"]
            and source["session_id"] is not None
            and source["session_id"] == event["session_id"]
            and source["event_id"] != event["event_id"]
            and conn.execute(
                "SELECT 1 FROM sales WHERE event_id=? AND device_id=? AND session_id=?",
                (source["event_id"], source["device_id"], source["session_id"]),
            ).fetchone() is not None
            and conn.execute("SELECT 1 FROM events WHERE event_id=?", (event["event_id"],)).fetchone() is None
        )
        if valid and event["api_version"] == 2:
            valid = conn.execute(
                "SELECT 1 FROM events WHERE device_id=? AND event_seq=?",
                (event["device_id"], event["event_seq"]),
            ).fetchone() is None
    else:
        valid = False
    if not valid:
        raise ValueError("Invalid v2 conflict classification")


def register_classified_conflict(classification: EventClassification) -> int:
    """Persist only a conflict decision, after the caller has ended its transaction."""
    if classification.decision not in (
        EventDecision.EVENT_ID_CONFLICT, EventDecision.EVENT_SEQUENCE_CONFLICT,
    ) or classification.original is None:
        raise ValueError("Expected classified conflict")
    return register_conflict(classification.decision.value, classification.original, classification.incoming)
