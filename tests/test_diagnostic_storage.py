import sqlite3
from dataclasses import replace

import pytest

from mta_project.storage.diagnostic import (
    DiagnosticBatch,
    DiagnosticConflict,
    DiagnosticEvent,
    DiagnosticSnapshot,
    DiagnosticStorageError,
    DiagnosticStore,
)


@pytest.fixture
def store(tmp_path):
    op = tmp_path / "mta.db"
    with sqlite3.connect(op) as conn:
        conn.execute("CREATE TABLE inventory(quantity INTEGER)")
        conn.execute("INSERT INTO inventory VALUES (7)")
    result = DiagnosticStore(tmp_path / "mta_diag.db", op)
    result.provision()
    return result


def batch():
    return DiagnosticBatch(
        "MTA-001", "boot-a", "0.4.14-DIAG", None, 0,
        DiagnosticSnapshot(100, {"state": "IDLE"}),
        (DiagnosticEvent(1, 90, None, "STATE", "INFO", "CHANGED", {"to": "IDLE"}),),
    )


def rows(store, table):
    with sqlite3.connect(store.path) as conn:
        return conn.execute(f"SELECT * FROM {table}").fetchall()


def test_insert_and_repeat(store):
    first = store.persist(batch())
    assert (first.accepted_sequences, first.inserted, first.duplicates, first.snapshot_status) == ((1,), 1, 0, "stored")
    original = rows(store, "diag_events")
    snapshot = rows(store, "diag_snapshots")
    replay = store.persist(batch())
    assert (replay.inserted, replay.duplicates, replay.snapshot_status) == (0, 1, "duplicate")
    assert rows(store, "diag_events") == original
    assert rows(store, "diag_snapshots") == snapshot


def test_conflict_rolls_back_whole_batch(store):
    b = batch()
    store.persist(b)
    before = [rows(store, t) for t in ("diag_boots", "diag_events", "diag_snapshots")]
    new = replace(b.events[0], diag_seq=2)
    changed = replace(b.events[0], data={"to": "ERROR"})
    with pytest.raises(DiagnosticConflict):
        store.persist(replace(b, dropped_events=3, events=(new, changed)))
    assert [rows(store, t) for t in ("diag_boots", "diag_events", "diag_snapshots")] == before


def test_stale_snapshot_and_drop_counter(store):
    b = batch()
    store.persist(replace(b, dropped_events=4))
    old = rows(store, "diag_snapshots")
    assert store.persist(replace(b, snapshot=DiagnosticSnapshot(99, {"state": "ERROR"}))).snapshot_status == "stale"
    assert rows(store, "diag_snapshots") == old
    assert rows(store, "diag_boots")[0][-1] == 4


def test_equal_uptime_conflict(store):
    b = batch()
    store.persist(b)
    with pytest.raises(DiagnosticConflict):
        store.persist(replace(b, snapshot=DiagnosticSnapshot(100, {"state": "ERROR"})))


def test_boot_isolation(store):
    b = batch()
    store.persist(b)
    store.persist(replace(b, boot_id="boot-b"))
    assert len(rows(store, "diag_events")) == 2
    assert len(rows(store, "diag_snapshots")) == 2


def test_operational_unchanged(store):
    before = store.operational_path.read_bytes()
    store.persist(batch())
    assert store.operational_path.read_bytes() == before


def test_same_path_refused(store):
    with pytest.raises(DiagnosticStorageError):
        DiagnosticStore(store.operational_path, store.operational_path)


def test_hardlink_refused(store, tmp_path):
    alias = tmp_path / "alias.db"
    alias.hardlink_to(store.operational_path)
    with pytest.raises(DiagnosticStorageError):
        DiagnosticStore(alias, store.operational_path)


def test_existing_foreign_db_not_modified(store, tmp_path):
    other = tmp_path / "foreign.db"
    with sqlite3.connect(other) as conn:
        conn.execute("CREATE TABLE unrelated(x)")
    before = other.read_bytes()
    with pytest.raises(DiagnosticStorageError):
        DiagnosticStore(other, store.operational_path).provision()
    assert other.read_bytes() == before


def test_reopen(store):
    store.persist(batch())
    reopened = DiagnosticStore(store.path, store.operational_path)
    reopened.provision()
    assert reopened.persist(batch()).duplicates == 1


def test_replaced_file_refused(store):
    store.path.rename(store.path.with_suffix(".old"))
    store.path.touch()
    with pytest.raises(DiagnosticStorageError):
        store.persist(batch())


def test_disk_budget(store, monkeypatch):
    from mta_project.storage import diagnostic
    usage = diagnostic.shutil.disk_usage(store.path.parent)
    monkeypatch.setattr(diagnostic.shutil, "disk_usage", lambda _: usage._replace(free=0))
    with pytest.raises(DiagnosticStorageError):
        store.persist(batch())
    assert rows(store, "diag_events") == []


def test_boot_metadata_conflict(store):
    b = batch()
    store.persist(b)
    with pytest.raises(DiagnosticConflict):
        store.persist(replace(b, firmware_version="other"))


def test_duplicate_in_batch_refused(store):
    b = batch()
    with pytest.raises(ValueError):
        store.persist(replace(b, events=b.events * 2))
