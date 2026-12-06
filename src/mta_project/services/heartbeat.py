"""Heartbeat processing for the existing API v1."""

import logging
import sqlite3
from contextlib import closing
from datetime import UTC, datetime

from fastapi import HTTPException

from mta_project.models import Heartbeat
from mta_project.storage.operational import get_db_connection
from mta_project.time_utils import to_db_time
from mta_project.validation import configured_fault_codes, require_identifier

logger = logging.getLogger("mta_project.mta_server")


def process_heartbeat(data: Heartbeat):
    try:
        require_identifier(data.device_id, "device_id", 32)
        if data.state not in {
            "IDLE", "WAIT_PAYMENT", "DISPENSING", "SUCCESS", "EMPTY", "SERVICE",
            "SERVICE_DISPENSING", "WAIT_CLEAR_DISPENSER", "WAIT_SHUTTER_CLOSE", "ERROR",
        }:
            raise ValueError("Unknown machine state")
        require_identifier(data.active_error, "active_error", 64)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))

    try:
        with get_db_connection() as conn, closing(conn.cursor()) as cur:
            if data.active_error != "NONE" and data.active_error not in configured_fault_codes():
                raise HTTPException(400, "Unknown fault code")
            cur.execute(
                """
                    UPDATE devices
                    SET machine_state = ?,
                        active_error = COALESCE(
                            (
                                SELECT error_code
                                FROM device_errors
                                WHERE device_id = ?
                                  AND cleared_at IS NULL
                                ORDER BY occurred_at DESC, error_id DESC
                                LIMIT 1
                            ),
                            CASE
                                WHEN ? = 'ERROR' THEN ?
                                ELSE 'NONE'
                            END
                        ),
                        last_seen = ?
                    WHERE device_id = ?
                    """,
                (
                    data.state,
                    data.device_id,
                    data.state,
                    data.active_error,
                    to_db_time(datetime.now(UTC)),
                    data.device_id,
                ),
            )

            if cur.rowcount == 0:
                raise HTTPException(
                    status_code=404,
                    detail="Device not found",
                )

    except sqlite3.Error:
        logger.error("Heartbeat database failure")
        raise HTTPException(
            status_code=503,
            detail="Database temporarily unavailable",
        )

    return {"status": "ok"}
