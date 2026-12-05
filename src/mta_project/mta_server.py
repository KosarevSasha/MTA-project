"""MTA server v1.5 (stage 2): application assembly and entry point."""

import logging

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from mta_project.api.v1 import router as v1_router
from mta_project.api.web import router as web_router
from mta_project.config import get_listen_host, get_listen_port, load_env_file
from mta_project.web_templates import STATIC_DIR

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.include_router(web_router)
app.include_router(v1_router)

logger = logging.getLogger(__name__)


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

