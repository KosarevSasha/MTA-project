"""Read-only device and monitor queries for existing API v1."""

import logging
import sqlite3
from contextlib import closing
from datetime import UTC, datetime

from fastapi import HTTPException

from mta_project.services.faults import has_fault_status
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
        logger.error("Device lookup database failure")
        raise HTTPException(
            status_code=503,
            detail="Database temporarily unavailable",
        )

    if row is None:
        return {
            "status": "not_found",
            "device_id": None,
        }

    found_id, machine_state, active_error, last_seen = tuple(row)
    last_seen = from_db_time(last_seen)

    seconds_since_last_seen = None

    if last_seen is not None:
        seconds_since_last_seen = max(
            0.0,
            (datetime.now(UTC) - last_seen).total_seconds(),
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


def read_monitor(
    device_id: str, *, include_time_metadata: bool = False, include_fault_status: bool = False,
):
    """Keep the v1 response shape; extended metadata is internal opt-in only."""
    summary = {}
    active_faults = []
    try:
        with get_db_connection() as conn, closing(conn.cursor()) as cur:
            cur.execute("BEGIN")
            timed = has_fault_status(cur)
            if include_time_metadata and not timed:
                raise ValueError("Time metadata requires schema 7 or later")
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

            inventory_fields = "product_id, quantity"
            sale_fields = "session_id, product_id, price, sold_at"
            error_fields = "error_code, occurred_at, cleared_at"
            if include_time_metadata:
                inventory_fields += ", updated_at"
                sale_fields += ", received_at"
            if include_time_metadata or include_fault_status:
                error_fields += (", status" if timed else
                                 ", CASE WHEN cleared_at IS NULL THEN 'ACTIVE' ELSE 'CLEARED' END AS status")
            # Retain the legacy order for v1. The extended view uses registration
            # order, which does not imply occurrence chronology for unknown times.
            sale_order = "sale_id DESC" if include_time_metadata else "sold_at DESC, session_id DESC"
            error_order = "error_id DESC" if include_time_metadata else "occurred_at DESC, error_id DESC"
            cur.execute(
                f"SELECT {inventory_fields} FROM inventory WHERE device_id=? ORDER BY product_id",
                (device_id,),
            )
            inventory = [dict(row) for row in cur.fetchall()]
            cur.execute(
                f"SELECT {sale_fields} FROM sales WHERE device_id=? ORDER BY {sale_order} LIMIT 10",
                (device_id,),
            )
            sales = [dict(row) for row in cur.fetchall()]
            cur.execute(
                f"SELECT {error_fields} FROM device_errors WHERE device_id=? ORDER BY {error_order} LIMIT 10",
                (device_id,),
            )
            errors = [dict(row) for row in cur.fetchall()]
            if include_time_metadata:
                totals = cur.execute(
                    "SELECT COUNT(*), COALESCE(SUM(price),0), "
                    "COUNT(CASE WHEN sold_at IS NULL THEN 1 END), "
                    "COALESCE(SUM(CASE WHEN sold_at IS NULL THEN price ELSE 0 END),0) "
                    "FROM sales WHERE device_id=?", (device_id,),
                ).fetchone()
                summary = dict(zip(
                    ("sale_count", "revenue", "unknown_time_count", "unknown_time_revenue"),
                    totals, strict=True,
                ))
                active_faults = [dict(row) for row in cur.execute(
                    "SELECT error_code,occurred_at,status FROM device_errors "
                    "WHERE device_id=? AND status='ACTIVE' ORDER BY error_id DESC",
                    (device_id,),
                )]
    except sqlite3.Error:
        logger.error("Monitor database failure")
        raise HTTPException(status_code=503, detail="Database temporarily unavailable")

    device = dict(device)
    last_seen = from_db_time(device["last_seen"])
    age = (
        max(0.0, (datetime.now(UTC) - last_seen).total_seconds())
        if last_seen is not None
        else None
    )
    device["communication"] = "ONLINE" if age is not None and age <= 30 else "OFFLINE"
    device["seconds_since_last_seen"] = round(age, 1) if age is not None else None
    result = {"device": device, "inventory": inventory, "sales": sales, "errors": errors}
    if include_time_metadata:
        result.update(summary=summary, active_faults=active_faults)
    return result
