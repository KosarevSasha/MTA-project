"""MTA server v1.5 (stage 2): application assembly and entry point."""

import logging
import sqlite3
from contextlib import ExitStack, asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from mta_project.api.diagnostic import configure_diagnostics
from mta_project.api.diagnostic import router as diagnostic_router
from mta_project.api.v1 import router as v1_router
from mta_project.api.web import router as web_router
from mta_project.config import get_listen_host, get_listen_port, load_env_file
from mta_project.maintenance.locking import maintenance_lock
from mta_project.maintenance.migrations import MigrationError, inspect
from mta_project.storage.operational import (
    OperationalIdentityError,
    file_identity,
    get_db_path,
    start_guard,
    stop_guard,
)
from mta_project.web_templates import STATIC_DIR

logger = logging.getLogger(__name__)

# E8.6 enables schema 8; intermediate schema 7 remains blocked.
SUPPORTED_OPERATIONAL_VERSIONS = frozenset({0, 1, 2, 3, 4, 5, 6, 8})


@asynccontextmanager
async def lifespan(application: FastAPI):
    application.state.operational_ready = False
    start_guard(None)
    with ExitStack() as locks:
        try:
            locks.enter_context(maintenance_lock(Path(get_db_path())))
            identity = file_identity()
            version = inspect(Path(get_db_path()))
            if file_identity() != identity:
                raise MigrationError("Operational file changed during startup")
            if version not in SUPPORTED_OPERATIONAL_VERSIONS:
                raise MigrationError("Unsupported operational schema version")
        except (OSError, sqlite3.Error, RuntimeError):
            logger.exception("Operational schema unavailable; operational API disabled")
        else:
            start_guard(identity)
            application.state.operational_ready = True
            logger.info("Operational schema ready: version %s", version)
        configure_diagnostics(application)
        try:
            yield
        finally:
            application.state.diagnostic_store = None
            application.state.operational_ready = False
            stop_guard()


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def request_validation_error(request, exc):
    # Pydantic error input and arbitrary field names can contain confidential data.
    return JSONResponse(status_code=422, content={"detail": "Invalid request data"})


@app.exception_handler(OperationalIdentityError)
async def operational_identity_error(request, exc):
    return JSONResponse(status_code=503, content={"detail": "Operational database unavailable"})


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.include_router(web_router)
app.include_router(v1_router)
app.include_router(diagnostic_router)


def main():
    """Entry point for `uv run server`; host/port from UVICORN_HOST/UVICORN_PORT."""
    import argparse

    import uvicorn

    parser = argparse.ArgumentParser(description="Run the MTA server")
    parser.add_argument("--env-file", default=".env", help="default: .env")
    args = parser.parse_args()
    if not load_env_file(args.env_file):
        logger.warning("env file %s not found", args.env_file)

    uvicorn.run(
        app,
        host=get_listen_host(),
        port=get_listen_port(),
    )

