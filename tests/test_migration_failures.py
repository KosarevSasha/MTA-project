"""Failure injection and real HTTP recovery tests on disposable databases."""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from contextlib import closing, contextmanager

import pytest
from conftest import ADMIN_PASSWORD, _free_port, _password_hash

from mta_project.maintenance import migrations
from mta_project.maintenance.integrity import capture
from mta_project.maintenance.locking import MaintenanceBusyError, maintenance_lock


@pytest.fixture
def lab(tmp_path):
    root = tmp_path / "scripts"
    directory = root / "migrations" / "operational"
    directory.mkdir(parents=True)
    path = tmp_path / "lab.db"
    with closing(sqlite3.connect(path)) as conn, conn:
        for name in migrations.BASELINE_FILES:
            sql = (migrations.ROOT / name).read_bytes()
            (root / name).write_bytes(sql)
            conn.executescript(sql.decode("utf-8"))
        conn.execute("INSERT INTO devices (device_id) VALUES ('MTA-001')")
        conn.execute("INSERT INTO products (product_id) VALUES ('COLA')")
        conn.execute("INSERT INTO inventory VALUES ('MTA-001', 'COLA', 7)")
    migrations.apply_baseline(path, tmp_path / "baseline.db", root=root)
    (directory / "002_extend.sql").write_text(
        "ALTER TABLE inventory ADD COLUMN updated_at TEXT;", encoding="utf-8"
    )
    return path, root, directory


def _snapshot(path):
    with closing(sqlite3.connect(path)) as conn:
        return capture(conn)


def _assert_unchanged(path, root, before):
    assert migrations.inspect(path, root=root) == 1
    assert _snapshot(path) == before


def test_backup_failure(lab, tmp_path, monkeypatch):
    path, root, _ = lab
    before = _snapshot(path)

    def fail(*args, **kwargs):
        raise OSError("simulated backup failure")

    monkeypatch.setattr(migrations, "_backup", fail)
    with pytest.raises(OSError, match="backup failure"):
        migrations.apply_pending(path, tmp_path / "backup.db", root=root)
    _assert_unchanged(path, root, before)


def test_ledger_write_failure(lab, tmp_path, monkeypatch):
    path, root, _ = lab
    before = _snapshot(path)
    original = migrations._execute_script

    def execute(conn, sql):
        original(conn, sql)

        def authorizer(action, arg1, arg2, database, trigger):
            if action == sqlite3.SQLITE_INSERT and arg1 == "schema_migrations":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        conn.set_authorizer(authorizer)

    monkeypatch.setattr(migrations, "_execute_script", execute)
    with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
        migrations.apply_pending(path, tmp_path / "backup.db", root=root)
    _assert_unchanged(path, root, before)


def test_commit_failure(lab, tmp_path, monkeypatch):
    path, root, _ = lab
    before = _snapshot(path)
    original = migrations._apply_one

    def apply(conn, *args):
        original(conn, *args)

        def authorizer(action, arg1, arg2, database, trigger):
            if action == sqlite3.SQLITE_TRANSACTION and arg1 == "COMMIT":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        conn.set_authorizer(authorizer)

    monkeypatch.setattr(migrations, "_apply_one", apply)
    with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
        migrations.apply_pending(path, tmp_path / "backup.db", root=root)
    _assert_unchanged(path, root, before)


def test_locked_database(lab, tmp_path, monkeypatch):
    path, root, _ = lab
    before = _snapshot(path)
    original = migrations._connect

    @contextmanager
    def connect(path, *, writable=False):
        with original(path, writable=writable) as conn:
            conn.execute("PRAGMA busy_timeout = 50")
            yield conn

    monkeypatch.setattr(migrations, "_connect", connect)
    with closing(sqlite3.connect(path)) as blocker:
        blocker.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            migrations.apply_pending(path, tmp_path / "backup.db", root=root)
        blocker.rollback()
    assert not (tmp_path / "backup.db").exists()
    _assert_unchanged(path, root, before)


def test_interrupted_migration(lab, tmp_path, monkeypatch):
    path, root, _ = lab
    before = _snapshot(path)
    original = migrations._execute_script

    def interrupt(conn, sql):
        original(conn, sql)
        raise KeyboardInterrupt

    monkeypatch.setattr(migrations, "_execute_script", interrupt)
    with pytest.raises(KeyboardInterrupt):
        migrations.apply_pending(path, tmp_path / "backup.db", root=root)
    _assert_unchanged(path, root, before)


def test_retry_after_failure(lab, tmp_path):
    path, root, directory = lab
    script = directory / "002_extend.sql"
    valid = script.read_text(encoding="utf-8")
    script.write_text(valid + "INSERT INTO missing VALUES (1);", encoding="utf-8")
    with pytest.raises(sqlite3.OperationalError):
        migrations.apply_pending(path, tmp_path / "failed.db", root=root)
    assert migrations.inspect(path, root=root) == 1
    script.write_text(valid, encoding="utf-8")
    assert migrations.apply_pending(path, tmp_path / "retry.db", root=root) == [2]
    assert migrations.inspect(path, root=root) == 2


def test_restore_disposable_copy(lab, tmp_path):
    path, root, _ = lab
    before = _snapshot(path)
    backup = tmp_path / "backup.db"
    migrations.apply_pending(path, backup, root=root)
    restored = tmp_path / "restored.db"
    shutil.copyfile(backup, restored)
    _assert_unchanged(restored, root, before)
    assert migrations.inspect(path, root=root) == 2


def test_wal_backup_includes_committed_rows(lab, tmp_path):
    path, root, _ = lab
    with closing(sqlite3.connect(path)) as writer:
        assert writer.execute("PRAGMA journal_mode = WAL").fetchone()[0] == "wal"
        writer.execute("PRAGMA wal_autocheckpoint = 0")
        writer.execute("UPDATE inventory SET quantity = 9")
        writer.commit()
        before = _snapshot(path)
        backup = tmp_path / "wal-backup.db"
        assert migrations.apply_pending(path, backup, root=root) == [2]
        _assert_unchanged(backup, root, before)
        with closing(sqlite3.connect(path)) as conn:
            assert conn.execute("SELECT quantity FROM inventory").fetchone() == (9,)


@contextmanager
def _server(path, log_path):
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    env = {
        **os.environ,
        "MTA_DB_PATH": str(path),
        "MTA_ADMIN_PASSWORD_HASH": _password_hash(ADMIN_PASSWORD),
        "MTA_SESSION_SECRET": "s" * 48,
        "MTA_DEVICE_KEYS": json.dumps({"MTA-001": "k" * 40, "MTA-002": "k" * 40}),
    }
    with log_path.open("w", encoding="utf-8") as log:
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "mta_project.mta_server:app",
             "--host", "127.0.0.1", "--port", str(port)],
            cwd=migrations.ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 15
            last_error = None
            while True:
                if proc.poll() is not None or time.monotonic() > deadline:
                    pytest.fail(
                        f"Test server failed readiness check: {log_path}; "
                        f"exit={proc.poll()}, last_error={last_error}"
                    )
                try:
                    with urllib.request.urlopen(url + "/login", timeout=1):
                        break
                except (urllib.error.URLError, ConnectionError) as error:
                    last_error = error
                    time.sleep(0.1)
            yield url
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def _send_load(url, event_id="E3-5-LOAD", quantity=2):
    body = {
        "device_id": "MTA-001",
        "event_id": event_id,
        "event_type": "LOAD",
        "created_at": "2026-12-05T10:00:00Z",
        "data": {"product_id": "COLA", "quantity": quantity},
    }
    request = urllib.request.Request(
        url + "/api/v1/device/events", data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "X-MTA-Key": "k" * 40},
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        with error:
            return error.code, json.load(error)


def test_http_refuses_incompatible_database(lab, tmp_path):
    path, _, _ = lab
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE unexpected (x INTEGER)")
    before = _snapshot(path)
    with _server(path, tmp_path / "refused.log") as url:
        status, body = _send_load(url)
        assert status == 503
        assert body == {"detail": "Operational database schema unavailable"}
    assert _snapshot(path) == before


def test_http_recovers_after_restart(lab, tmp_path):
    path, _, _ = lab
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE unexpected (x INTEGER)")
    with _server(path, tmp_path / "before.log") as url:
        assert _send_load(url)[0] == 503
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("DROP TABLE unexpected")
    with _server(path, tmp_path / "after.log") as url:
        status, body = _send_load(url)
        assert status == 200
        assert body["status"] == "accepted"
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT quantity FROM inventory").fetchone() == (9,)
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone() == (1,)


def test_http_identity_replacement_latches_until_restart(lab, tmp_path):
    path, _, _ = lab
    replacement = tmp_path / "replacement.db"
    original = tmp_path / "original.db"
    with closing(sqlite3.connect(path)) as src, closing(sqlite3.connect(replacement)) as dst:
        src.backup(dst)
    replacement_before = _snapshot(replacement)
    with _server(path, tmp_path / "identity-before.log") as url:
        status, body = _send_load(url, "A07-FIRST")
        assert status == 200
        assert body["status"] == "accepted"
        original_before = _snapshot(path)
        # No SQLite connection or WAL sidecar may remain open during the
        # simulated replacement. This is a disposable database only.
        for suffix in ("-wal", "-shm"):
            assert not path.with_name(path.name + suffix).exists()
        path.rename(original)
        replacement.rename(path)
        status, body = _send_load(url, "A07-SECOND")
        assert status == 503
        assert "status" not in body
        assert _snapshot(path) == replacement_before
        path.rename(replacement)
        original.rename(path)
        assert _send_load(url, "A07-SECOND")[0] == 503
        assert _snapshot(path) == original_before
    with _server(path, tmp_path / "identity-after.log") as url:
        status, body = _send_load(url, "A07-SECOND")
        assert status == 200
        assert body["status"] == "accepted"
        status, body = _send_load(url, "A07-SECOND")
        assert status == 200
        assert body["status"] == "already_accepted"
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT quantity FROM inventory").fetchone() == (11,)
        assert conn.execute("SELECT event_id FROM events ORDER BY event_id").fetchall() == [
            ("A07-FIRST",), ("A07-SECOND",),
        ]
    assert _snapshot(replacement) == replacement_before
    assert "Operational database identity changed" in (
        tmp_path / "identity-before.log"
    ).read_text(encoding="utf-8")


def test_running_server_refuses_migration(lab, tmp_path):
    path, root, _ = lab
    before = _snapshot(path)
    backup = tmp_path / "blocked.db"
    with _server(path, tmp_path / "running.log") as url:
        with pytest.raises(MaintenanceBusyError):
            migrations.apply_pending(path, backup, root=root)
        assert not backup.exists()
        assert _send_load(url)[0] == 200
    assert _snapshot(path) != before
    assert migrations.apply_pending(path, backup, root=root) == [2]


def test_maintenance_refuses_server_and_second_manager(lab, tmp_path):
    path, root, _ = lab
    before = _snapshot(path)
    backup = tmp_path / "blocked.db"
    with maintenance_lock(path):
        with pytest.raises(MaintenanceBusyError):
            migrations.apply_pending(path, backup, root=root)
        with _server(path, tmp_path / "blocked-server.log") as url:
            assert _send_load(url)[0] == 503
        assert not backup.exists()
        assert _snapshot(path) == before
    with _server(path, tmp_path / "restarted-server.log") as url:
        assert _send_load(url)[0] == 200


def test_lock_released_after_exception(lab):
    path, _, _ = lab
    with pytest.raises(RuntimeError, match="simulated failure"), maintenance_lock(path):
        raise RuntimeError("simulated failure")
    with maintenance_lock(path):
        pass


def test_lock_released_after_process_termination(lab, tmp_path):
    path, _, _ = lab
    ready = tmp_path / "lock-ready"
    code = (
        "import sys,time; from pathlib import Path; "
        "from mta_project.maintenance.locking import maintenance_lock; "
        "lock=maintenance_lock(Path(sys.argv[1])); lock.__enter__(); "
        "Path(sys.argv[2]).touch(); time.sleep(60)"
    )
    with subprocess.Popen(
        [sys.executable, "-c", code, str(path), str(ready)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    ) as proc:
        try:
            deadline = time.monotonic() + 10
            while not ready.exists():
                if proc.poll() is not None or time.monotonic() >= deadline:
                    pytest.fail("Child process did not acquire maintenance lock")
                time.sleep(0.05)
            with pytest.raises(MaintenanceBusyError), maintenance_lock(path):
                pytest.fail("Second owner acquired lock")
        finally:
            proc.kill()
            proc.wait(timeout=5)
    with maintenance_lock(path):
        pass


def test_post_commit_cleanup_failure_preserves_commit(lab, tmp_path, monkeypatch):
    path, root, directory = lab
    (directory / "003_later.sql").write_text(
        "ALTER TABLE inventory ADD COLUMN later TEXT;", encoding="utf-8"
    )
    backup = tmp_path / "post-commit.db"
    report = migrations.MigrationReport("test", str(path), str(backup))
    original = migrations._restore_foreign_keys

    def fail_after_commit(conn):
        # Reference databases have no main filename. Fail only on the real DB.
        if conn.execute("PRAGMA database_list").fetchone()[2]:
            raise migrations.MigrationError("simulated FK restore failure")
        original(conn)

    monkeypatch.setattr(migrations, "_restore_foreign_keys", fail_after_commit)
    with pytest.raises(migrations.MigrationError, match="simulated FK restore failure"):
        migrations.apply_pending(path, backup, root=root, report=report)
    assert report.outcome == "FAILED"
    assert report.steps[0]["outcome"] == "COMMIT"
    assert len(report.steps) == 1
    assert report.backup_verified
    assert migrations.inspect(path, root=root) == 2
    assert migrations.inspect(backup, root=root) == 1


@pytest.mark.parametrize("version", [0, 1, 2, 3, 4, 5, 6])
def test_http_conflict_schema_compatibility(tmp_path, version):
    path = tmp_path / "compat.db"
    with closing(sqlite3.connect(path)) as conn, conn:
        for name in migrations.BASELINE_FILES:
            conn.executescript((migrations.ROOT / name).read_text(encoding="utf-8"))
        conn.execute("INSERT INTO devices (device_id) VALUES ('MTA-001')")
        conn.execute("INSERT INTO products (product_id) VALUES ('COLA')")
        conn.execute("INSERT INTO inventory VALUES ('MTA-001', 'COLA', 7)")
    if version >= 1:
        migrations.apply_baseline(path, tmp_path / "baseline.db")
    if version >= 2:
        root = tmp_path / "scripts"
        directory = root / "migrations" / "operational"
        directory.mkdir(parents=True)
        for name in migrations.BASELINE_FILES:
            shutil.copyfile(migrations.RESOURCE_ROOT / name, root / name)
        packaged = migrations.RESOURCE_ROOT / "migrations" / "operational"
        for script in packaged.glob("*.sql"):
            if int(script.name[:3]) <= version:
                shutil.copyfile(script, directory / script.name)
        assert migrations.apply_pending(path, tmp_path / "before.db", root=root) == list(
            range(2, version + 1)
        )
    assert migrations.inspect(path) == version
    with _server(path, tmp_path / "compat.log") as url:
        status, body = _send_load(url)
        assert status == 200
        assert body["status"] == "accepted"
        status, body = _send_load(url)
        assert status == 200
        assert body["status"] == "already_accepted"
        status, body = _send_load(url, quantity=3)
        if version < 2:
            assert status == 503
            assert body == {"detail": "Event cannot be acknowledged"}
        else:
            assert status == 409
            assert body == {"detail": "Event ID conflict"}
    assert migrations.inspect(path) == version
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT quantity FROM inventory").fetchone() == (9,)
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone() == (1,)
        if version >= 2:
            assert conn.execute("SELECT COUNT(*) FROM event_conflicts").fetchone() == (1,)
            assert conn.execute("SELECT COUNT(*) FROM event_conflict_history").fetchone() == (1,)
        else:
            assert conn.execute(
                "SELECT COUNT(*) FROM sqlite_schema WHERE name='event_conflicts'"
            ).fetchone() == (0,)


@pytest.mark.parametrize("version", [0, 1, 2, 3, 4, 5, 6])
def test_http_sale_session_schema_compatibility(tmp_path, version):
    from virtualmta import VirtualMTA

    path = tmp_path / "sale-compat.db"
    with closing(sqlite3.connect(path)) as conn, conn:
        for name in migrations.BASELINE_FILES:
            conn.executescript((migrations.ROOT / name).read_text(encoding="utf-8"))
        conn.execute("INSERT INTO products (product_id) VALUES ('COLA')")
        for device_id in ("MTA-001", "MTA-002"):
            conn.execute("INSERT INTO devices (device_id) VALUES (?)", (device_id,))
            conn.execute("INSERT INTO inventory VALUES (?, 'COLA', 7)", (device_id,))
    if version >= 1:
        migrations.apply_baseline(path, tmp_path / "baseline.db")
    if version >= 2:
        root = tmp_path / "scripts"
        directory = root / "migrations" / "operational"
        directory.mkdir(parents=True)
        for name in migrations.BASELINE_FILES:
            shutil.copyfile(migrations.RESOURCE_ROOT / name, root / name)
        packaged = migrations.RESOURCE_ROOT / "migrations" / "operational"
        for script in packaged.glob("*.sql"):
            if int(script.name[:3]) <= version:
                shutil.copyfile(script, directory / script.name)
        assert migrations.apply_pending(path, tmp_path / "before.db", root=root) == list(
            range(2, version + 1)
        )
    assert migrations.inspect(path) == version
    with _server(path, tmp_path / "sale-compat.log") as url:
        first = VirtualMTA(url, "MTA-001", "k" * 40)
        second = VirtualMTA(url, "MTA-002", "k" * 40)
        original = {
            "device_id": "MTA-001", "event_id": "E6-ORIGINAL", "session_id": "E6-SESSION",
            "event_type": "SALE", "created_at": "2026-12-06T08:00:00Z",
            "data": {"product_id": "COLA", "price": 150, "payment": "SUCCESS", "dispense": "SUCCESS"},
        }
        endpoint = "/api/v1/device/events"
        assert first.post(endpoint, original) == (200, {"status": "accepted", "event_id": "E6-ORIGINAL"})
        assert first.post(endpoint, original) == (200, {"status": "already_accepted", "event_id": "E6-ORIGINAL"})
        duplicate = {**original, "event_id": "E6-DUPLICATE"}
        expected = (503, {"detail": "Event cannot be acknowledged"}) if version < 2 else (
            409, {"detail": "Sale session conflict"},
        )
        assert first.post(endpoint, duplicate) == expected
        cross = {**original, "device_id": "MTA-002", "event_id": "E6-CROSS"}
        status, answer = second.post(endpoint, cross)
        assert status == (200 if version >= 4 else 400)
        if version >= 4:
            assert answer["status"] == "accepted"
        else:
            assert "status" not in answer
    assert migrations.inspect(path) == version
    with closing(sqlite3.connect(path)) as conn:
        count = 2 if version >= 4 else 1
        assert conn.execute("SELECT COUNT(*), SUM(price) FROM sales").fetchone() == (count, 150 * count)
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone() == (count,)
        assert conn.execute("SELECT quantity FROM inventory ORDER BY device_id").fetchall() == [
            (6,), (6 if version >= 4 else 7,),
        ]
        if version >= 2:
            assert conn.execute(
                "SELECT conflict_type, event_id, original_event_id, occurrence_count FROM event_conflicts",
            ).fetchall() == [("SESSION_CONFLICT", "E6-DUPLICATE", "E6-ORIGINAL", 1)]
            assert conn.execute("SELECT COUNT(*) FROM event_conflict_history").fetchone() == (1,)
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
