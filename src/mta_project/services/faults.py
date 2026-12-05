"""Fault updates using the caller-owned operational transaction."""

import json
import sqlite3

from mta_project.models import DeviceEvent
from mta_project.time_utils import to_db_time


def set_fault(cur: sqlite3.Cursor, event: DeviceEvent):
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
