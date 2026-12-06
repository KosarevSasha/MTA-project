"""Conflict registry tests on an explicitly migrated disposable database."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from threading import Barrier

import pytest

from mta_project.maintenance.migrations import (
    BASELINE_FILES,
    ROOT,
    apply_baseline,
    apply_pending,
)
from mta_project.services import conflicts
from mta_project.services.event_normalizer import canonical_v1


def event(quantity=10, **extra):
    return canonical_v1(
        "E1", "MTA-001", "LOAD", None, datetime(2026, 12, 6, tzinfo=UTC),
        {"product_id": "COLA", "quantity": quantity, **extra},
    )


@pytest.fixture
def registry(tmp_path, monkeypatch):
    path = tmp_path / "registry.db"
    with closing(sqlite3.connect(path)) as conn, conn:
        for name in BASELINE_FILES:
            conn.executescript((ROOT / name).read_text(encoding="utf-8"))
        conn.execute("INSERT INTO devices (device_id) VALUES ('MTA-001')")
        conn.execute("INSERT INTO products (product_id) VALUES ('COLA')")
        conn.execute("INSERT INTO inventory VALUES ('MTA-001','COLA',10)")
        conn.execute(
            "INSERT INTO events VALUES ('E1','MTA-001','LOAD',NULL,"
            "'2026-12-06T00:00:00Z','{\"product_id\":\"COLA\",\"quantity\":10}')"
        )
    apply_baseline(path, tmp_path / "base.db")
    apply_pending(path, tmp_path / "before-v2.db")
    monkeypatch.setenv("MTA_DB_PATH", str(path))
    with closing(sqlite3.connect(path)) as conn:
        yield conn
        assert conn.execute("SELECT quantity FROM inventory").fetchone()[0] == 10
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0] == 0


def register(quantity=15, **extra):
    return conflicts.register_conflict("EVENT_ID_CONFLICT", event(), event(quantity, **extra))


def test_register_and_group(registry):
    first = register()
    assert register() == first
    assert register(20) != first
    assert registry.execute(
        "SELECT occurrence_count,status FROM event_conflicts ORDER BY conflict_id"
    ).fetchall() == [(2, "OPEN"), (1, "OPEN")]
    assert registry.execute("SELECT COUNT(*) FROM event_conflict_history").fetchone()[0] == 2


def test_hash_collision(registry, monkeypatch):
    monkeypatch.setattr(conflicts, "fingerprint", lambda _: "a" * 64)
    first = register()
    assert register(20) != first
    assert register() == first
    assert registry.execute("SELECT COUNT(*) FROM event_conflicts").fetchone()[0] == 2


def test_concurrent_registration(registry):
    # Exercise simultaneous first opens, not only already initialized WAL connections.
    barrier = Barrier(4, timeout=10)

    def concurrent_register(_):
        barrier.wait()
        return register()

    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(concurrent_register, range(8)))
    assert len(set(ids)) == 1
    assert registry.execute("SELECT occurrence_count FROM event_conflicts").fetchone()[0] == 8
    assert registry.execute("SELECT COUNT(*) FROM event_conflict_history").fetchone()[0] == 1


def test_history_failure_rolls_back(registry):
    with registry:
        registry.execute(
            "CREATE TRIGGER fail_history BEFORE INSERT ON event_conflict_history "
            "BEGIN SELECT RAISE(ABORT, 'simulated failure'); END"
        )
    with pytest.raises(sqlite3.IntegrityError, match="simulated failure"):
        register()
    assert registry.execute("SELECT COUNT(*) FROM event_conflicts").fetchone()[0] == 0


def test_redacted_payload_not_grouped(registry):
    first = register(token="secret-value")
    assert register(token="another-secret") != first
    assert register(token="secret-value") != first
    for (payload,) in registry.execute("SELECT incoming_payload FROM event_conflicts"):
        assert "secret" not in payload
        assert "token" not in payload
        assert '"redacted":true' in payload


def test_clock_regression(registry, monkeypatch):
    monkeypatch.setattr(conflicts, "_now", lambda: "2026-12-06T10:00:00.000000Z")
    first = register()
    monkeypatch.setattr(conflicts, "_now", lambda: "2026-12-06T09:00:00.000000Z")
    assert register() == first
    assert registry.execute(
        "SELECT first_seen_at,last_seen_at FROM event_conflicts"
    ).fetchone() == ("2026-12-06T10:00:00.000000Z",) * 2


def test_reopen_preserves_history(registry):
    first = register()
    with registry:
        registry.execute(
            "INSERT INTO event_conflict_history "
            "(conflict_id,old_status,new_status,changed_at,changed_by,comment) "
            "VALUES (?, 'OPEN','UNDER_REVIEW','2026-12-06T10:00:00.000000Z','ENGINEER',NULL)",
            (first,),
        )
        registry.execute(
            "INSERT INTO event_conflict_history "
            "(conflict_id,old_status,new_status,changed_at,changed_by,comment) "
            "VALUES (?, 'UNDER_REVIEW','RESOLVED','2026-12-06T11:00:00.000000Z','ENGINEER','fixed')",
            (first,),
        )
        registry.execute(
            "UPDATE event_conflicts SET status='RESOLVED',resolved_at='2026-12-06T11:00:00.000000Z',"
            "resolved_by='ENGINEER',resolution_note='fixed' WHERE conflict_id=?", (first,),
        )
    assert register() == first
    assert registry.execute(
        "SELECT status,resolved_at,resolved_by,resolution_note,occurrence_count FROM event_conflicts"
    ).fetchone() == ("OPEN", None, None, None, 2)
    assert registry.execute(
        "SELECT new_status FROM event_conflict_history ORDER BY history_id"
    ).fetchall() == [("OPEN",), ("UNDER_REVIEW",), ("RESOLVED",), ("OPEN",)]


def test_identical_not_registered(registry):
    with pytest.raises(ValueError, match="Identical"):
        conflicts.register_conflict("EVENT_ID_CONFLICT", event(), event())
    assert registry.execute("SELECT COUNT(*) FROM event_conflicts").fetchone()[0] == 0


@pytest.mark.parametrize("version", [0, 1])
def test_conflict_registry_requires_schema_two(tmp_path, monkeypatch, version):
    path = tmp_path / "legacy.db"
    with closing(sqlite3.connect(path)) as conn:
        for name in BASELINE_FILES:
            conn.executescript((ROOT / name).read_text(encoding="utf-8"))
    if version == 1:
        apply_baseline(path, tmp_path / "baseline.db")
    monkeypatch.setenv("MTA_DB_PATH", str(path))
    with pytest.raises(sqlite3.OperationalError):
        register()
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM sqlite_schema WHERE name='event_conflicts'"
        ).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
