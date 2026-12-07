"""Existing API v1 routes; request and response contracts unchanged."""

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from mta_project.auth import require_device_key, require_operator
from mta_project.models import DeviceEvent, Heartbeat
from mta_project.services.event_normalizer import validate_wire_json
from mta_project.services.events import process_event
from mta_project.services.heartbeat import process_heartbeat
from mta_project.services.monitor import read_device, read_monitor
from mta_project.storage.operational import OperationalIdentityError, check_identity
from mta_project.validation import bad_request


def require_operational_schema(request: Request):
    if not getattr(request.app.state, "operational_ready", False):
        raise HTTPException(503, "Operational database schema unavailable")
    try:
        check_identity()
    except OperationalIdentityError as error:
        request.app.state.operational_ready = False
        raise HTTPException(503, "Operational database unavailable") from error


router = APIRouter(dependencies=[Depends(require_operational_schema)])
operator_required = Depends(require_operator)


async def check_event_wire(request: Request):
    return await request.body()


@router.post("/api/v1/device/heartbeat")
def heartbeat(
    data: Heartbeat, x_mta_key: str | None = Header(default=None),
    raw: bytes = Depends(check_event_wire),
):
    require_device_key(data.device_id, x_mta_key)
    try:
        validate_wire_json(raw, heartbeat=True)
    except (ValueError, TypeError, OverflowError, RecursionError) as error:
        raise HTTPException(400, "Invalid or ambiguous heartbeat JSON") from error
    return process_heartbeat(data)


@router.get("/api/v1/devices/{device_id}")
def get_device(device_id: str, _operator=operator_required):
    return read_device(device_id)


@router.post("/api/v1/device/events")
def receive_event(
    event: DeviceEvent,
    x_mta_key: str | None = Header(default=None),
    raw: bytes = Depends(check_event_wire),
):
    require_device_key(event.device_id, x_mta_key)
    try:
        raw_created_at = validate_wire_json(raw)
    except (ValueError, TypeError, OverflowError, RecursionError) as error:
        raise bad_request(event.event_id, "Invalid or ambiguous event JSON") from error
    return process_event(event, raw_created_at=raw_created_at)


# --- MTA Monitor 1.0: read-only dashboard, using existing SQLite tables ---
@router.get("/api/v1/monitor/{device_id}")
def monitor_device(device_id: str, include_fault_status: bool = False, _operator=operator_required):
    return read_monitor(device_id, include_fault_status=include_fault_status)
