"""Heartbeat processing for the existing API v1."""

import logging
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from fastapi import HTTPException

from mta_project.models import Heartbeat
from mta_project.storage.operational import get_db_connection
from mta_project.time_utils import to_db_time
from mta_project.validation import require_text

logger = logging.getLogger("mta_project.mta_server")


def process_heartbeat(data: Heartbeat):
    try:
        require_text(data.device_id, "device_id")
        require_text(data.state, "state")
        require_text(data.active_error, "active_error")
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))

    try:
        with get_db_connection() as conn, closing(conn.cursor()) as cur:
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
                    to_db_time(datetime.now(timezone.utc)),
                    data.device_id,
                ),
            )

            if cur.rowcount == 0:
                raise HTTPException(
                    status_code=404,
                    detail="Device not found",
                )

    except sqlite3.Error:
        logger.exception("Heartbeat database failure")
        raise HTTPException(
            status_code=503,
            detail="Database temporarily unavailable",
        )

    return {"status": "ok"}
