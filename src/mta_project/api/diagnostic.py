"""DS-02 diagnostic ingestion, explicitly enabled for an isolated bench."""
import logging
import os
import sqlite3
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from mta_project.auth import require_device_key, require_operator
from mta_project.services.diagnostic_protocol import (
    LEVELS,
    MAX_BODY,
    MAX_INT,
    SOURCES,
    boot_uuid,
    decode_batch,
    token,
)
from mta_project.services.diagnostic_reader import (
    PAGE_MAX,
    BootNotFound,
    DiagnosticReader,
)
from mta_project.services.event_normalizer import parse_json
from mta_project.storage.diagnostic import (
    DiagnosticConflict,
    DiagnosticStorageError,
    DiagnosticStore,
)
from mta_project.storage.operational import get_db_path

logger = logging.getLogger(__name__)
router = APIRouter()


def configure_diagnostics(app):
    app.state.diagnostic_store = None
    if os.getenv("MTA_DIAG_ENVIRONMENT") not in {"DEV", "TEST"}:
        return
    path = os.getenv("MTA_DIAG_DB_PATH")
    if not path:
        return
    try:
        store = DiagnosticStore(Path(path), Path(get_db_path()).absolute())
        store.provision()
    except (OSError, sqlite3.Error, RuntimeError, ValueError):
        logger.error("Diagnostic storage unavailable")
        return
    app.state.diagnostic_store = store


@router.post("/api/v1/diagnostics")
async def receive_diagnostics(request: Request):
    store = getattr(request.app.state, "diagnostic_store", None)
    if store is None:
        raise HTTPException(503, "Diagnostic service unavailable")
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "Expected application/json")
    if request.headers.get("content-encoding", "identity").lower() != "identity":
        raise HTTPException(415, "Unsupported content encoding")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_BODY:
            raise HTTPException(413, "Diagnostic request too large")
        raw.extend(chunk)
    try:
        document = parse_json(bytes(raw).decode("utf-8"))
        if not isinstance(document, dict) or not isinstance(document.get("device_id"), str):
            raise TypeError("Invalid envelope")
    except (ValueError, TypeError, RecursionError, OverflowError) as error:
        raise HTTPException(400, "Invalid diagnostic packet") from error
    require_device_key(document["device_id"], request.headers.get("x-mta-key"))
    try:
        batch = decode_batch(document)
        result = await run_in_threadpool(store.persist, batch)
    except DiagnosticConflict as error:
        raise HTTPException(409, "Diagnostic identity conflict") from error
    except (ValueError, TypeError, RecursionError, OverflowError) as error:
        raise HTTPException(400, "Invalid diagnostic packet") from error
    except (DiagnosticStorageError, sqlite3.Error, OSError, RuntimeError) as error:
        logger.error("Diagnostic batch persistence unavailable")
        raise HTTPException(503, "Diagnostic storage unavailable") from error
    return {
        "status": "accepted",
        "device_id": batch.device_id,
        "boot_id": batch.boot_id,
        "accepted_sequences": list(result.accepted_sequences),
        "snapshot_status": result.snapshot_status,
        "inserted": result.inserted,
        "duplicates": result.duplicates,
    }


def _reader(request: Request):
    store = getattr(request.app.state, "diagnostic_store", None)
    if store is None:
        raise HTTPException(503, "Diagnostic service unavailable")
    return DiagnosticReader(store)


def _read(request, device_id, boot_id, operation, **kwargs):
    try:
        token(device_id, 32)
        if boot_id is not None:
            boot_uuid(boot_id)
        reader = _reader(request)
        if operation == "boots":
            result = reader.boots(device_id, **kwargs)
        elif operation == "snapshot":
            result = reader.snapshot(device_id, boot_id)
        elif operation == "events":
            result = reader.journal(device_id, boot_id, **kwargs)
        else:
            result = reader.export(device_id, boot_id, **kwargs)
    except BootNotFound as error:
        raise HTTPException(404, "Diagnostic boot not found") from error
    except (ValueError, TypeError) as error:
        raise HTTPException(400, "Invalid diagnostic query") from error
    except (DiagnosticStorageError, sqlite3.Error, OSError, RuntimeError) as error:
        logger.error("Diagnostic read unavailable")
        raise HTTPException(503, "Diagnostic storage unavailable") from error
    headers = {"Cache-Control": "no-store"}
    if operation == "export":
        headers["Content-Disposition"] = f'attachment; filename="diagnostics-{device_id}-{boot_id}.json"'
    return JSONResponse(result, headers=headers)


def _filters(source, level, after_seq, through_seq):
    if (source is not None and source not in SOURCES
            or level is not None and level not in LEVELS
            or through_seq is not None and after_seq > through_seq):
        raise HTTPException(400, "Invalid diagnostic filter")


@router.get("/api/v1/diagnostics/{device_id}/boots", dependencies=[Depends(require_operator)])
def diagnostic_boots(request: Request, device_id: str,
                     limit: int = Query(100, ge=1, le=PAGE_MAX),
                     offset: int = Query(0, ge=0, le=1_000_000)):
    return _read(request, device_id, None, "boots", limit=limit, offset=offset)


@router.get("/api/v1/diagnostics/{device_id}/snapshot", dependencies=[Depends(require_operator)])
def diagnostic_snapshot(request: Request, device_id: str, boot_id: str | None = None):
    return _read(request, device_id, boot_id, "snapshot")


@router.get("/api/v1/diagnostics/{device_id}/boots/{boot_id}/events",
            dependencies=[Depends(require_operator)])
def diagnostic_events(request: Request, device_id: str, boot_id: str,
                      after_seq: int = Query(0, ge=0, le=MAX_INT),
                      through_seq: int | None = Query(None, ge=0, le=MAX_INT),
                      limit: int = Query(100, ge=1, le=PAGE_MAX),
                      source: str | None = None, level: str | None = None):
    _filters(source, level, after_seq, through_seq)
    return _read(request, device_id, boot_id, "events", after=after_seq,
                 through=through_seq, limit=limit, source=source, level=level)


@router.get("/api/v1/diagnostics/{device_id}/boots/{boot_id}/export",
            dependencies=[Depends(require_operator)])
def diagnostic_export(request: Request, device_id: str, boot_id: str,
                      after_seq: int = Query(0, ge=0, le=MAX_INT),
                      through_seq: int | None = Query(None, ge=0, le=MAX_INT),
                      limit: int = Query(PAGE_MAX, ge=1, le=PAGE_MAX),
                      source: str | None = None, level: str | None = None):
    _filters(source, level, after_seq, through_seq)
    return _read(request, device_id, boot_id, "export", after=after_seq,
                 through=through_seq, limit=limit, source=source, level=level)
