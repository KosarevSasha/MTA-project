"""Fault updates using the caller-owned operational transaction."""

import json
import sqlite3

from mta_project.models import DeviceEvent
from mta_project.time_utils import (
    compare_calendar_times,
    normalize_calendar_time,
    to_db_time,
)


def set_fault(cur: sqlite3.Cursor, event: DeviceEvent):
    if has_fault_status(cur):
        apply_fault_projection(
            cur, event_id=event.event_id, device_id=event.device_id,
            event_type="ERROR_SET", data=event.data, occurrence=to_db_time(event.created_at),
        )
        return
    cur.execute(
        """
        INSERT INTO device_errors (
            device_id,
            error_code,
            occurred_at,
            set_event_id,
            details
        )
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (device_id, error_code)
            WHERE cleared_at IS NULL
        DO NOTHING
        """,
        (
            event.device_id,
            event.data["error_code"],
            to_db_time(event.created_at),
            event.event_id,
            json.dumps(event.data),
        ),
    )

    cur.execute(
        """
        UPDATE devices
        SET active_error = ?
        WHERE device_id = ?
        """,
        (
            event.data["error_code"],
            event.device_id,
        ),
    )


def clear_fault(cur: sqlite3.Cursor, event: DeviceEvent):
    if has_fault_status(cur):
        apply_fault_projection(
            cur, event_id=event.event_id, device_id=event.device_id,
            event_type="ERROR_CLEAR", data=event.data, occurrence=to_db_time(event.created_at),
        )
        return
    cur.execute(
        """
        UPDATE device_errors
        SET cleared_at = ?,
            clear_event_id = ?
        WHERE error_id = (
            SELECT error_id
            FROM device_errors
            WHERE device_id = ?
              AND error_code = ?
              AND cleared_at IS NULL
        )
        RETURNING error_id
        """,
        (
            to_db_time(event.created_at),
            event.event_id,
            event.device_id,
            event.data["error_code"],
        ),
    )

    if not cur.fetchall():
        raise ValueError("No active fault with this error_code")

    cur.execute(
        """
        UPDATE devices
        SET active_error = COALESCE(
            (
                SELECT error_code
                FROM device_errors
                WHERE device_id = ?
                  AND cleared_at IS NULL
                ORDER BY occurred_at DESC, error_id DESC
                LIMIT 1
            ),
            'NONE'
        )
        WHERE device_id = ?
        """,
        (
            event.device_id,
            event.device_id,
        ),
    )


def has_fault_status(cur: sqlite3.Cursor) -> bool:
    return any(row[1] == "status" for row in cur.execute("PRAGMA table_info(device_errors)"))


def apply_fault_projection(
    cur: sqlite3.Cursor, *, event_id: str, device_id: str,
    event_type: str, data: dict, occurrence: str | None,
):
    """Schema-7 projection; caller validates event, owns transaction and ACK."""
    if not cur.connection.in_transaction:
        raise RuntimeError("Fault projection requires caller transaction")
    if not has_fault_status(cur):
        raise ValueError("Fault projection requires schema 7")
    if occurrence is not None and normalize_calendar_time(occurrence) != occurrence:
        raise ValueError("Canonical occurrence time required")
    code = data["error_code"]
    if event_type == "ERROR_SET":
        cur.execute(
            "INSERT INTO device_errors (device_id,error_code,occurred_at,set_event_id,details,status) "
            "VALUES (?,?,?,?,?,'ACTIVE') ON CONFLICT (device_id,error_code) "
            "WHERE status='ACTIVE' DO NOTHING",
            (device_id, code, occurrence, event_id, json.dumps(data)),
        )
        cur.execute("UPDATE devices SET active_error=? WHERE device_id=?", (code, device_id))
    elif event_type == "ERROR_CLEAR":
        row = cur.execute(
            "SELECT error_id,occurred_at FROM device_errors "
            "WHERE device_id=? AND error_code=? AND status='ACTIVE'",
            (device_id, code),
        ).fetchone()
        if row is None:
            raise ValueError("No active fault with this error_code")
        try:
            order = compare_calendar_times(row[1], occurrence)
        except (ValueError, TypeError, OverflowError) as error:
            raise sqlite3.OperationalError("Invalid historical fault timestamp") from error
        if order == 1:
            raise ValueError("Invalid fault timestamps or constraints")
        # Schema 7 still has its historical lexical CHECK; a valid instant may
        # fail that CHECK for noncanonical legacy timestamps. Never rewrite history.
        cur.execute(
            "UPDATE device_errors SET cleared_at=?,clear_event_id=?,status='CLEARED' WHERE error_id=?",
            (occurrence, event_id, row[0]),
        )
        cur.execute(
            "UPDATE devices SET active_error=COALESCE((SELECT error_code FROM device_errors "
            "WHERE device_id=? AND status='ACTIVE' ORDER BY error_id DESC LIMIT 1),'NONE') "
            "WHERE device_id=?", (device_id, device_id),
        )
    else:
        raise ValueError("Unsupported fault event")
