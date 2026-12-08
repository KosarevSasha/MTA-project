"""Operational startup checks without changing the configured database."""

import asyncio
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi import HTTPException, Request
from schema_fixtures import (
    migrate_to_eight,
    migrate_to_nine,
    migrate_to_seven,
    migrate_to_six,
)

from mta_project.api.v1 import require_operational_schema
from mta_project.maintenance.migrations import (
    BASELINE_FILES,
    ROOT,
    apply_baseline,
    apply_pending,
)
from mta_project.mta_server import app, lifespan
from mta_project.storage.operational import OperationalIdentityError, get_db_connection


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


@pytest.mark.parametrize("problem", ["replacement", "missing", "path_change"])
def test_runtime_identity_change_blocks_until_restart(tmp_path, monkeypatch, problem):
    path = tmp_path / "operational.db"
    replacement = tmp_path / "replacement.db"
    original = tmp_path / "original.db"
    _legacy(path)
    shutil.copyfile(path, replacement)
    monkeypatch.setenv("MTA_DB_PATH", str(path))

    async def run():
        async with lifespan(app):
            request = Request({"type": "http", "app": app})
            require_operational_schema(request)
            if problem == "path_change":
                monkeypatch.setenv("MTA_DB_PATH", str(replacement))
            else:
                path.rename(original)
                if problem == "replacement":
                    replacement.rename(path)
            with pytest.raises(HTTPException) as exc:
                require_operational_schema(request)
            assert exc.value.status_code == 503
            with pytest.raises(OperationalIdentityError), get_db_connection():
                pytest.fail("Changed database must not be opened")
            if problem == "path_change":
                monkeypatch.setenv("MTA_DB_PATH", str(path))
            else:
                if path.exists():
                    path.unlink()
                original.rename(path)
            with pytest.raises(HTTPException):
                require_operational_schema(request)
        async with lifespan(app):
            require_operational_schema(Request({"type": "http", "app": app}))
            with get_db_connection() as conn:
                assert conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0] == 0

    asyncio.run(run())


def test_runtime_wal_writes_keep_identity(tmp_path, monkeypatch):
    path = tmp_path / "operational.db"
    _legacy(path)
    monkeypatch.setenv("MTA_DB_PATH", str(path))

    async def run():
        async with lifespan(app):
            request = Request({"type": "http", "app": app})
            for index in range(3):
                require_operational_schema(request)
                with get_db_connection() as conn:
                    conn.execute("INSERT INTO devices (device_id) VALUES (?)", (f"MTA-{index}",))
            require_operational_schema(request)
            with get_db_connection() as conn:
                assert conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0] == 3

    asyncio.run(run())


def test_storage_detects_replacement_without_api_guard(tmp_path, monkeypatch):
    path = tmp_path / "operational.db"
    replacement = tmp_path / "replacement.db"
    _legacy(path)
    shutil.copyfile(path, replacement)
    monkeypatch.setenv("MTA_DB_PATH", str(path))

    async def run():
        async with lifespan(app):
            replacement.replace(path)
            with pytest.raises(OperationalIdentityError), get_db_connection():
                pytest.fail("Replacement must not be opened")
            with pytest.raises(HTTPException):
                require_operational_schema(Request({"type": "http", "app": app}))

    asyncio.run(run())


@pytest.mark.parametrize("problem", ["low", "text", "missing", "orphan", "duplicate"])
def test_invalid_sequence_blocks_startup(tmp_path, monkeypatch, problem):
    path = tmp_path / "operational.db"
    _legacy(path)
    apply_baseline(path, tmp_path / "baseline.db")
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("INSERT INTO devices (device_id) VALUES ('MTA-001')")
        conn.execute("INSERT INTO events VALUES ('E1', 'MTA-001', 'ERROR_SET', NULL, '2026-01-01', '{}')")
        conn.execute(
            "INSERT INTO device_errors (error_id, device_id, error_code, occurred_at, set_event_id) "
            "VALUES (10, 'MTA-001', 'FAULT', '2026-01-01', 'E1')"
        )
        sql = {
            "low": "UPDATE sqlite_sequence SET seq=1",
            "text": "UPDATE sqlite_sequence SET seq='bad'",
            "missing": "DELETE FROM sqlite_sequence",
            "orphan": "INSERT INTO sqlite_sequence VALUES ('unknown', 1)",
            "duplicate": "INSERT INTO sqlite_sequence VALUES ('device_errors', 10)",
        }
        conn.execute(sql[problem])
    before = path.read_bytes()
    _check_startup(path, monkeypatch, ready=False)
    assert path.read_bytes() == before


def test_conflict_schema_starts(tmp_path, monkeypatch):
    path = tmp_path / "operational.db"
    _legacy(path)
    apply_baseline(path, tmp_path / "baseline.db")
    assert migrate_to_six(path, tmp_path / "before-v2.db") == [2, 3, 4, 5, 6]
    before = path.read_bytes()
    _check_startup(path, monkeypatch, ready=True)
    assert path.read_bytes() == before


def test_e82_schema7_startup_blocked(tmp_path, monkeypatch):
    path = tmp_path / "operational.db"
    _legacy(path)
    apply_baseline(path, tmp_path / "baseline.db")
    assert migrate_to_seven(path, tmp_path / "before.db") == [2, 3, 4, 5, 6, 7]
    before = path.read_bytes()
    _check_startup(path, monkeypatch, ready=False)
    assert path.read_bytes() == before


def test_e863_schema8_startup_supported(tmp_path, monkeypatch):
    path = tmp_path / "operational.db"
    _legacy(path)
    apply_baseline(path, tmp_path / "baseline.db")
    assert migrate_to_eight(path, tmp_path / "before.db") == [2, 3, 4, 5, 6, 7, 8]
    before = path.read_bytes()
    _check_startup(path, monkeypatch, ready=True)
    assert path.read_bytes() == before


def test_e92_schema9_startup_blocked(tmp_path, monkeypatch):
    path = tmp_path / "operational.db"
    _legacy(path)
    apply_baseline(path, tmp_path / "baseline.db")
    assert migrate_to_nine(path, tmp_path / "before.db") == [2, 3, 4, 5, 6, 7, 8, 9]
    before = path.read_bytes()
    _check_startup(path, monkeypatch, ready=False)
    assert path.read_bytes() == before


def test_e9_f04_schema10_startup_blocked(tmp_path, monkeypatch):
    path = tmp_path / "operational.db"
    _legacy(path)
    apply_baseline(path, tmp_path / "baseline.db")
    assert apply_pending(path, tmp_path / "before.db") == [2, 3, 4, 5, 6, 7, 8, 9, 10]
    before = path.read_bytes()
    _check_startup(path, monkeypatch, ready=False)
    assert path.read_bytes() == before
