"""MTA server v1.5 (stage 2): application assembly and entry point."""

import logging
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from mta_project.api.v1 import router as v1_router
from mta_project.api.web import router as web_router
from mta_project.config import get_listen_host, get_listen_port, load_env_file
from mta_project.maintenance.migrations import MigrationError, inspect
from mta_project.storage.operational import get_db_path
from mta_project.web_templates import STATIC_DIR

logger = logging.getLogger(__name__)

# Both legacy and registered baseline schemas are compatible with this build.
SUPPORTED_OPERATIONAL_VERSIONS = frozenset({0, 1})


@asynccontextmanager
async def lifespan(application: FastAPI):
    application.state.operational_ready = False
    try:
        version = inspect(Path(get_db_path()))
        if version not in SUPPORTED_OPERATIONAL_VERSIONS:
            raise MigrationError("Unsupported operational schema version")
    except (MigrationError, OSError, sqlite3.Error):
        logger.exception("Operational schema unavailable; operational API disabled")
    else:
        application.state.operational_ready = True
        logger.info("Operational schema ready: version %s", version)
    try:
        yield
    finally:
        application.state.operational_ready = False


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.include_router(web_router)
app.include_router(v1_router)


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

