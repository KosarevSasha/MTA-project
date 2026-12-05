"""Operational startup checks without changing the configured database."""

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi import HTTPException, Request

from mta_project.api.v1 import require_operational_schema
from mta_project.maintenance.migrations import BASELINE_FILES, ROOT, apply_baseline
from mta_project.mta_server import app, lifespan
from mta_project.storage.operational import get_db_connection


def _legacy(path: Path):
    with closing(sqlite3.connect(path)) as conn:
        for name in BASELINE_FILES:
            conn.executescript((ROOT / name).read_text(encoding="utf-8"))


def _check_startup(path, monkeypatch, *, ready):
    monkeypatch.setenv("MTA_DB_PATH", str(path))

    async def run():
        async with lifespan(app):
            assert app.state.operational_ready is ready
            request = Request({"type": "http", "app": app})
            if ready:
                require_operational_schema(request)
            else:
                with pytest.raises(HTTPException) as exc:
                    require_operational_schema(request)
                assert exc.value.status_code == 503
        assert not app.state.operational_ready

    asyncio.run(run())


@pytest.mark.parametrize("registered", [False, True])
def test_supported_schema_starts(tmp_path, monkeypatch, registered):
    path = tmp_path / "operational.db"
    _legacy(path)
    if registered:
        apply_baseline(path, tmp_path / "backup.db")
    before = path.read_bytes()
    _check_startup(path, monkeypatch, ready=True)
    assert path.read_bytes() == before


@pytest.mark.parametrize("problem", ["missing", "unknown", "corrupt", "checksum", "newer"])
def test_unavailable_schema_disables_operational_api(tmp_path, monkeypatch, problem):
    path = tmp_path / "operational.db"
    if problem == "corrupt":
        path.write_bytes(b"not a database")
    elif problem != "missing":
        _legacy(path)
        if problem == "unknown":
            with closing(sqlite3.connect(path)) as conn, conn:
                conn.execute("CREATE TABLE unexpected (x INTEGER)")
        else:
            apply_baseline(path, tmp_path / "backup.db")
            with closing(sqlite3.connect(path)) as conn, conn:
                if problem == "checksum":
                    conn.execute("UPDATE schema_migrations SET checksum = 'changed'")
                else:
                    conn.execute(
                        "INSERT INTO schema_migrations SELECT 999, name, checksum, "
                        "applied_at, server_version, execution_ms FROM schema_migrations"
                    )
    before = path.read_bytes() if path.exists() else None
    _check_startup(path, monkeypatch, ready=False)
    assert (path.read_bytes() if path.exists() else None) == before


def test_runtime_missing_database_not_created(tmp_path, monkeypatch):
    path = tmp_path / "missing.db"
    monkeypatch.setenv("MTA_DB_PATH", str(path))
    with pytest.raises(sqlite3.OperationalError), get_db_connection():
        pytest.fail("Missing database must not be opened")
    assert not path.exists()
