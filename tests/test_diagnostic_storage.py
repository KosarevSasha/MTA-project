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


@pytest.mark.parametrize("suffix", ["-wal", "-shm", "-journal"])
@pytest.mark.parametrize("operational_suffix", ["", "-wal", "-shm", "-journal", ".maintenance.lock"])
def test_symmetric_sidecar_path_collision(tmp_path, suffix, operational_suffix):
    # All 15 pairs: choose names so a diagnostic sidecar and an operational
    # reserved path coincide. No SQLite connection or file creation.
    if operational_suffix and not suffix.endswith(operational_suffix):
        # Distinct suffix strings cannot produce identical final components.
        # Cover these pairs using a hardlink instead, with real file identity.
        op = tmp_path / "commercial.db"
        diag = tmp_path / "diagnostic.db"
        reserved = op.with_name(op.name + operational_suffix)
        reserved.write_bytes(b"operational sentinel")
        alias = diag.with_name(diag.name + suffix)
        alias.hardlink_to(reserved)
        before = reserved.read_bytes()
        with pytest.raises(DiagnosticStorageError):
            DiagnosticStore(diag, op)
        assert reserved.read_bytes() == alias.read_bytes() == before
    else:
        diag = tmp_path / "collision"
        op = tmp_path / ("collision" + suffix.removesuffix(operational_suffix)) if operational_suffix else tmp_path / ("collision" + suffix)
        with pytest.raises(DiagnosticStorageError):
            DiagnosticStore(diag, op)
        assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("suffix", ["-wal", "-shm", "-journal"])
def test_diagnostic_sidecar_hardlink_to_operational_main(store, tmp_path, suffix):
    diag = tmp_path / "alias.db"
    sidecar = diag.with_name(diag.name + suffix)
    before = store.operational_path.read_bytes()
    sidecar.hardlink_to(store.operational_path)
    with pytest.raises(DiagnosticStorageError):
        DiagnosticStore(diag, store.operational_path)
    assert store.operational_path.read_bytes() == sidecar.read_bytes() == before


def test_late_sidecar_alias_rejected_before_connection(store):
    sidecar = store.path.with_name(store.path.name + "-journal")
    before = store.operational_path.read_bytes()
    sidecar.hardlink_to(store.operational_path)
    with pytest.raises(DiagnosticStorageError):
        store.persist(batch())
    with pytest.raises(DiagnosticStorageError), store.read_connection():
        pytest.fail("Unsafe reader must not open")
    assert store.operational_path.read_bytes() == sidecar.read_bytes() == before


@pytest.mark.parametrize("suffix", ["-wal", "-shm", "-journal"])
def test_diagnostic_sidecar_symlink_to_operational_main(store, tmp_path, suffix):
    diag = tmp_path / "symlink.db"
    sidecar = diag.with_name(diag.name + suffix)
    try:
        sidecar.symlink_to(store.operational_path)
    except OSError as exc:
        # Windows runners may lack symlink privilege; hardlink cases remain mandatory.
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("Windows symlink privilege unavailable")
        raise
    before = store.operational_path.read_bytes()
    with pytest.raises(DiagnosticStorageError):
        DiagnosticStore(diag, store.operational_path)
    assert store.operational_path.read_bytes() == before


def test_distinct_paths_allowed(store):
    assert store.persist(batch()).inserted == 1
    with store.read_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM diag_events").fetchone()[0] == 1
