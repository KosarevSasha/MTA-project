"""DS-02 diagnostic ingestion, explicitly enabled for an isolated bench."""
import logging
import os
import sqlite3
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from mta_project.auth import require_device_key
from mta_project.services.diagnostic_protocol import MAX_BODY, decode_batch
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
