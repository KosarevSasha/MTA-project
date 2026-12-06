"""Validation and error responses for existing API v1 events."""

import os
import re
import sqlite3

from fastapi import HTTPException

from mta_project.services.faults import has_fault_status

SQLITE_INTEGER_MAX = 2**63 - 1

EVENT_DATA_FIELDS = {
    "LOAD": {"product_id", "quantity"},
    "UNLOAD": {"product_id", "quantity"},
    "SALE": {"product_id", "price", "payment", "dispense"},
    "ERROR_SET": {"error_code"},
    "ERROR_CLEAR": {"error_code"},
}


def validate_new_event_fields(event):
    if event.data.keys() - EVENT_DATA_FIELDS[event.event_type]:
        raise ValueError("Unexpected event data fields")


def valid_identifier(value, max_length: int) -> bool:
    return (
        isinstance(value, str)
        and 1 <= len(value) <= max_length
        and re.fullmatch(r"[A-Za-z0-9_-]+", value) is not None
    )


def require_identifier(value, field: str, max_length: int):
    if not valid_identifier(value, max_length):
        raise ValueError(f"{field} has invalid identifier format")


def configured_fault_codes() -> frozenset[str]:
    # Explicit deployment configuration; no automatic registration from incoming events.
    raw = os.getenv(
        "MTA_FAULT_CODES",
        "DISPENSE_FAILURE,UNCLASSIFIED_ERROR,COIN_JAM,DISPENSER_STUCK,COOLING_FAIL",
    )
    codes = frozenset(code.strip() for code in raw.split(","))
    if any(not valid_identifier(code, 64) or code == "NONE" for code in codes):
        raise sqlite3.OperationalError("Invalid fault dictionary configuration")
    return codes


def validate_new_event_identifiers(cur: sqlite3.Cursor, event):
    for field in ("quantity", "price"):
        if field in event.data and event.data[field] > SQLITE_INTEGER_MAX:
            raise ValueError(f"data.{field} exceeds integer storage range")
    require_identifier(event.device_id, "device_id", 32)
    require_identifier(event.event_id, "event_id", 64)
    if event.session_id is not None:
        require_identifier(event.session_id, "session_id", 64)
    if event.event_type in ("LOAD", "UNLOAD", "SALE"):
        product = event.data["product_id"]
        require_identifier(product, "data.product_id", 64)
        if cur.execute(
            "SELECT 1 FROM products WHERE product_id=?", (product,),
        ).fetchone() is None:
            raise ValueError("Unknown product")
    if event.event_type in ("ERROR_SET", "ERROR_CLEAR"):
        code = event.data["error_code"]
        # A previously accepted active legacy fault may still need clearing.
        # Never permit an unregistered code to create a new fault.
        active = "status='ACTIVE'" if has_fault_status(cur) else "cleared_at IS NULL"
        if event.event_type == "ERROR_CLEAR" and cur.execute(
            f"SELECT 1 FROM device_errors WHERE device_id=? AND error_code=? AND {active}",
            (event.device_id, code),
        ).fetchone() is not None:
            return
        require_identifier(code, "data.error_code", 64)
        if code not in configured_fault_codes():
            raise ValueError("Unknown fault code")


def require_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value


def require_positive_int(value, field):
    if type(value) is not int or value <= 0:
        raise ValueError(f"{field} must be a positive integer")
    return value


def validate_event(event):
    require_text(event.event_id, "event_id")
    require_text(event.device_id, "device_id")

    if event.created_at.tzinfo is None or event.created_at.utcoffset() is None:
        raise ValueError("created_at must include timezone")

    if event.event_type not in (
        "SALE",
        "LOAD",
        "UNLOAD",
        "ERROR_SET",
        "ERROR_CLEAR",
    ):
        raise ValueError("unsupported event_type")

    if event.event_type in ("LOAD", "UNLOAD"):
        require_text(event.data.get("product_id"), "data.product_id")
        require_positive_int(event.data.get("quantity"), "data.quantity")

    if event.event_type in ("ERROR_SET", "ERROR_CLEAR"):
        require_text(event.data.get("error_code"), "data.error_code")

    if event.event_type == "SALE":
        require_text(event.session_id, "session_id")
        require_text(event.data.get("product_id"), "data.product_id")
        require_positive_int(event.data.get("price"), "data.price")

        if event.data.get("payment") != "SUCCESS":
            raise ValueError("SALE requires payment=SUCCESS")

        if event.data.get("dispense") != "SUCCESS":
            raise ValueError("SALE requires dispense=SUCCESS")


def bad_request(_event_id, reason):
    return HTTPException(
        status_code=400,
        detail={
            "status": "bad_request",
            "event_id": None,
            "reason": reason,
        },
    )
