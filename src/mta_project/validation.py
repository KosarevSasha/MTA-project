"""Validation and error responses for existing API v1 events."""

from fastapi import HTTPException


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


def bad_request(event_id, reason):
    return HTTPException(
        status_code=400,
        detail={
            "status": "bad_request",
            "event_id": event_id,
            "reason": reason,
        },
    )
