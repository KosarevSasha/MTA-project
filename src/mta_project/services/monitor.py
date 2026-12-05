"""Read-only device and monitor queries for existing API v1."""

import logging
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from fastapi import HTTPException

from mta_project.storage.operational import get_db_connection
from mta_project.time_utils import from_db_time

logger = logging.getLogger("mta_project.mta_server")


def read_device(device_id: str):
    try:
        with get_db_connection() as conn, closing(conn.cursor()) as cur:
            cur.execute(
                """
                    SELECT device_id, machine_state, active_error, last_seen
                    FROM devices
                    WHERE device_id = ?
                    """,
                (device_id,),
            )

            row = cur.fetchone()

    except sqlite3.Error:
        logger.exception("Device lookup database failure")
        raise HTTPException(
            status_code=503,
            detail="Database temporarily unavailable",
        )

    if row is None:
        return {
            "status": "not_found",
            "device_id": device_id,
        }

    found_id, machine_state, active_error, last_seen = tuple(row)
    last_seen = from_db_time(last_seen)

    seconds_since_last_seen = None

    if last_seen is not None:
        seconds_since_last_seen = max(
            0.0,
            (datetime.now(timezone.utc) - last_seen).total_seconds(),
        )

    communication = (
        "ONLINE"
        if (seconds_since_last_seen is not None and seconds_since_last_seen <= 30)
        else "OFFLINE"
    )

    return {
        "device_id": found_id,
        "communication": communication,
        "machine_state": machine_state,
        "active_error": active_error,
        "last_seen": last_seen,
        "seconds_since_last_seen": (
            round(seconds_since_last_seen, 1)
            if seconds_since_last_seen is not None
            else None
        ),
    }


def read_monitor(device_id: str):
    try:
        with get_db_connection() as conn:
            with closing(conn.cursor()) as cur:
                cur.execute(
                    """
                    SELECT device_id, name, location, machine_state,
                           active_error, last_seen
                    FROM devices WHERE device_id = ?
                """,
                    (device_id,),
                )
                device = cur.fetchone()
                if device is None:
                    raise HTTPException(status_code=404, detail="Device not found")

                cur.execute(
                    """
                    SELECT i.product_id, i.quantity
                    FROM inventory AS i
                    WHERE i.device_id = ?
                    ORDER BY i.product_id
                """,
                    (device_id,),
                )
                inventory = [dict(row) for row in cur.fetchall()]

                cur.execute(
                    """
                    SELECT session_id, product_id, price, sold_at
                    FROM sales WHERE device_id = ?
                    ORDER BY sold_at DESC, session_id DESC LIMIT 10
                """,
                    (device_id,),
                )
                sales = [dict(row) for row in cur.fetchall()]

                cur.execute(
                    """
                    SELECT error_code, occurred_at, cleared_at
                    FROM device_errors WHERE device_id = ?
                    ORDER BY occurred_at DESC, error_id DESC LIMIT 10
                """,
                    (device_id,),
                )
                errors = [dict(row) for row in cur.fetchall()]
    except sqlite3.Error:
        logger.exception("Monitor database failure")
        raise HTTPException(status_code=503, detail="Database temporarily unavailable")

    device = dict(device)
    last_seen = from_db_time(device["last_seen"])
    age = (
        max(0.0, (datetime.now(timezone.utc) - last_seen).total_seconds())
        if last_seen is not None
        else None
    )
    device["communication"] = "ONLINE" if age is not None and age <= 30 else "OFFLINE"
    device["seconds_since_last_seen"] = round(age, 1) if age is not None else None
    return {"device": device, "inventory": inventory, "sales": sales, "errors": errors}
