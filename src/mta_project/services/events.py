"""Operational event processing for the existing API v1."""

import json
import logging
import sqlite3
from contextlib import closing
from datetime import datetime

from fastapi import HTTPException

from mta_project.models import DeviceEvent
from mta_project.services.conflicts import register_conflict
from mta_project.services.event_normalizer import (
    canonical_stored_v1,
    canonical_stored_v2,
    canonical_v1,
    parse_json,
    validate_time_text,
)
from mta_project.services.faults import clear_fault, set_fault
from mta_project.storage.operational import get_db_connection
from mta_project.time_utils import to_db_time
from mta_project.validation import (
    SQLITE_INTEGER_MAX,
    bad_request,
    validate_event,
    validate_new_event_fields,
    validate_new_event_identifiers,
)

logger = logging.getLogger("mta_project.mta_server")


class CommercialConflict(Exception):
    """Carry the canonical original out of the rolled-back transaction."""

    def __init__(self, original: str, conflict_type: str, detail: str):
        super().__init__(detail)
        self.original = original
        self.conflict_type = conflict_type
        self.detail = detail


def _has_v2_metadata(row: sqlite3.Row) -> bool:
    # sqlite3.Row membership checks values, not column names.
    columns = row.keys()
    return "api_version" in columns


def _verify_sale_consistency(cur: sqlite3.Cursor, original: str):
    """Check the persisted sale projection against its canonical source event."""
    source = parse_json(original)
    sale = cur.execute(
        "SELECT event_id, device_id, session_id, product_id, price, payment, dispense, sold_at "
        "FROM sales WHERE event_id=?", (source["event_id"],),
    ).fetchone()
    try:
        if sale is None or source["event_type"] != "SALE":
            raise ValueError("Missing or invalid sale projection")
        data = source["data"]
        if (
            sale["device_id"] != source["device_id"]
            or sale["session_id"] != source["session_id"]
            or not isinstance(source["session_id"], str)
            or not source["session_id"].strip()
            or type(sale["price"]) is not int
            or type(data.get("price")) is not int
            or sale["price"] <= 0
            or any(sale[field] != data.get(field) for field in ("product_id", "price", "payment", "dispense"))
            or sale["payment"] != "SUCCESS"
            or sale["dispense"] != "SUCCESS"
        ):
            raise ValueError("Inconsistent sale projection")
        validate_time_text(sale["sold_at"])
        if to_db_time(datetime.fromisoformat(sale["sold_at"])) != source["created_at"]:
            raise ValueError("Inconsistent sale timestamp")
    except (ValueError, TypeError, OverflowError, RecursionError):
        logger.warning("Historical sale consistency check failed")
        raise HTTPException(503, "Event cannot be acknowledged") from None


def _check_sale_session(cur: sqlite3.Cursor, event: DeviceEvent):
    stored = cur.execute(
        "SELECT e.* "
        "FROM sales s LEFT JOIN events e ON e.event_id=s.event_id "
        "WHERE s.device_id=? AND s.session_id=?",
        (event.device_id, event.session_id),
    ).fetchone()
    if stored is None:
        # A missing projection must not permit a second event for an already recorded sale.
        orphan = cur.execute(
            "SELECT 1 FROM events WHERE device_id=? AND session_id=? AND event_type='SALE' LIMIT 1",
            (event.device_id, event.session_id),
        ).fetchone()
        if orphan is not None:
            logger.warning("Historical sale consistency check failed")
            raise HTTPException(503, "Event cannot be acknowledged")
        return
    try:
        if (
            stored["event_id"] is None
            or stored["device_id"] != event.device_id
            or stored["session_id"] != event.session_id
            or stored["event_type"] != "SALE"
        ):
            raise ValueError("Invalid sale event linkage")
        original = (
            canonical_stored_v2(stored)
            if _has_v2_metadata(stored) and stored["api_version"] == 2
            else canonical_stored_v1(stored)
        )
    except (ValueError, TypeError, OverflowError, RecursionError):
        logger.warning("Sale session comparison unavailable")
        raise HTTPException(503, "Event cannot be acknowledged") from None
    _verify_sale_consistency(cur, original)
    raise CommercialConflict(original, "SESSION_CONFLICT", "Sale session conflict")


def process_event(event: DeviceEvent):
    try:
        validate_event(event)
    except ValueError as error:
        raise bad_request(event.event_id, str(error))
    try:
        incoming = canonical_v1(
            event.event_id, event.device_id, event.event_type,
            event.session_id, event.created_at, event.data,
        )
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise bad_request(event.event_id, "Invalid event data") from None

    try:
        with get_db_connection() as conn, closing(conn.cursor()) as cur:
            # Serialize lookup and insertion; never write rejected payloads, even temporarily.
            conn.execute("BEGIN IMMEDIATE")
            stored = cur.execute(
                "SELECT * FROM events WHERE event_id = ?", (event.event_id,),
            ).fetchone()
            if stored is not None:
                try:
                    original = (
                        canonical_stored_v2(stored)
                        if _has_v2_metadata(stored) and stored["api_version"] == 2
                        else canonical_stored_v1(stored)
                    )
                except (ValueError, TypeError, OverflowError, RecursionError):
                    logger.warning("Event comparison unavailable")
                    raise HTTPException(503, "Event cannot be acknowledged")
                if incoming != original:
                    raise CommercialConflict(original, "EVENT_ID_CONFLICT", "Event ID conflict")
                if event.event_type == "SALE":
                    _verify_sale_consistency(cur, original)
                return {
                    "status": "already_accepted",
                    "event_id": event.event_id,
                }

            validate_new_event_fields(event)
            validate_new_event_identifiers(cur, event)
            if event.event_type == "SALE":
                _check_sale_session(cur, event)
            cur.execute(
                """
                INSERT INTO events (
                    event_id,
                    device_id,
                    event_type,
                    session_id,
                    created_at,
                    data
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.device_id,
                    event.event_type,
                    event.session_id,
                    to_db_time(event.created_at),
                    json.dumps(event.data),
                ),
            )

            if event.event_type == "SALE":
                cur.execute(
                    """
                    INSERT INTO sales (
                        session_id,
                        device_id,
                        product_id,
                        price,
                        payment,
                        dispense,
                        sold_at,
                        event_id
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event.session_id,
                        event.device_id,
                        event.data["product_id"],
                        event.data["price"],
                        event.data["payment"],
                        event.data["dispense"],
                        to_db_time(event.created_at),
                        event.event_id,
                    ),
                )

                cur.execute(
                    """
                    UPDATE inventory
                    SET quantity = quantity - 1
                    WHERE device_id = ?
                      AND product_id = ?
                      AND typeof(quantity) = 'integer'
                      AND quantity > 0
                    RETURNING quantity
                    """,
                    (
                        event.device_id,
                        event.data["product_id"],
                    ),
                )

                if not cur.fetchall():
                    raise ValueError("Product not found or inventory is empty")

            elif event.event_type == "LOAD":
                cur.execute(
                    """
                    UPDATE inventory
                    SET quantity = quantity + ?
                    WHERE device_id = ?
                      AND product_id = ?
                      AND typeof(quantity) = 'integer'
                      AND quantity <= ?
                    RETURNING quantity
                    """,
                    (
                        event.data["quantity"],
                        event.device_id,
                        event.data["product_id"],
                        SQLITE_INTEGER_MAX - event.data["quantity"],
                    ),
                )

                if not cur.fetchall():
                    raise ValueError("Inventory record unavailable or integer range exceeded")

            elif event.event_type == "UNLOAD":
                cur.execute(
                    """
                    UPDATE inventory
                    SET quantity = quantity - ?
                    WHERE device_id = ?
                      AND product_id = ?
                      AND typeof(quantity) = 'integer'
                      AND quantity >= ?
                    RETURNING quantity
                    """,
                    (
                        event.data["quantity"],
                        event.device_id,
                        event.data["product_id"],
                        event.data["quantity"],
                    ),
                )

                if not cur.fetchall():
                    raise ValueError("Product not found or insufficient inventory")

            elif event.event_type == "ERROR_SET":
                set_fault(cur, event)

            elif event.event_type == "ERROR_CLEAR":
                clear_fault(cur, event)

        return {
            "status": "accepted",
            "event_id": event.event_id,
        }

    except CommercialConflict as conflict:
        # The commercial context has already rolled back and closed.
        try:
            register_conflict(conflict.conflict_type, conflict.original, incoming)
        except (sqlite3.Error, ValueError, TypeError, OverflowError, RecursionError):
            logger.error("Conflict registration failed")
            raise HTTPException(503, "Event cannot be acknowledged")
        # No original data or foreign device identifiers in the response.
        raise HTTPException(409, conflict.detail)

    except ValueError as error:
        raise bad_request(event.event_id, str(error))

    except sqlite3.IntegrityError as error:
        code = getattr(error, "sqlite_errorname", "")
        if code == "SQLITE_CONSTRAINT_FOREIGNKEY":
            reason = "Unknown device or product"
        elif code in ("SQLITE_CONSTRAINT_UNIQUE", "SQLITE_CONSTRAINT_PRIMARYKEY"):
            reason = "Conflicting sale or session_id"
        elif code == "SQLITE_CONSTRAINT_CHECK":
            reason = "Invalid fault timestamps or constraints"
        else:
            logger.error("Event integrity failure")
            raise HTTPException(
                status_code=503,
                detail="Database temporarily unavailable",
            )
        raise bad_request(event.event_id, reason)

    except OverflowError:
        raise bad_request(event.event_id, "Integer storage range exceeded") from None

    except sqlite3.Error:
        logger.error("Event database failure")
        raise HTTPException(
            status_code=503,
            detail="Database temporarily unavailable",
        )
