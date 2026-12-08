"""E9.2 storage-only checks, without enabling schema 9 for HTTP."""

import sqlite3
from contextlib import closing

import pytest
from schema_fixtures import migrate_to_eight, migrate_to_nine

from mta_project.maintenance import migrations
from mta_project.maintenance.integrity import capture, differences

STAMP = "2026-12-08T05:00:00.000000Z"
CID = "550e8400-e29b-41d4-a716-446655440000"


@pytest.fixture
def schema8(tmp_path):
    path = tmp_path / "stock.db"
    with closing(sqlite3.connect(path)) as conn, conn:
        for name in migrations.BASELINE_FILES:
            conn.executescript((migrations.RESOURCE_ROOT / name).read_text(encoding="utf-8"))
        conn.execute("INSERT INTO devices(device_id) VALUES ('MTA-001'),('MTA-002')")
        conn.execute("INSERT INTO products(product_id) VALUES ('COLA')")
        conn.execute("INSERT INTO inventory VALUES ('MTA-001','COLA',7)")
    migrations.apply_baseline(path, tmp_path / "baseline.db")
    migrate_to_eight(path, tmp_path / "before8.db")
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("UPDATE inventory SET updated_at=?", (STAMP,))
    return path


@pytest.fixture
def stock_db(schema8, tmp_path):
    assert migrate_to_nine(schema8, tmp_path / "before9.db") == [9]
    with closing(sqlite3.connect(schema8)) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        yield conn


def _insert(conn, **changes):
    values = {
        "correction_id": CID,
        "device_id": "MTA-001",
        "product_id": "COLA",
        "old_quantity": 7,
        "new_quantity": 6,
        "old_revision": 0,
        "new_revision": 1,
        "reason_code": "OTHER",
        "reason": "Physical count",
        "operator_id": "engineer",
        "applied_at": STAMP,
        "related_conflict_id": None,
        "related_gap_id": None,
        "notes": None,
    }
    values.update(changes)
    cols = ",".join(values)
    placeholders = ",".join("?" for _ in values)
    conn.execute(f"INSERT INTO stock_corrections ({cols}) VALUES ({placeholders})", tuple(values.values()))


def test_e92_preservation(schema8, tmp_path):
    with closing(sqlite3.connect(schema8)) as conn:
        before = capture(conn)
        ledger = migrations._ledger(conn)
    backup = tmp_path / "before9.db"
    assert migrate_to_nine(schema8, backup) == [9]
    assert migrations.inspect(schema8) == 9
    assert migrations.inspect(backup) == 8
    with closing(sqlite3.connect(schema8)) as conn:
        assert not differences(conn, before)
        assert migrations._ledger(conn)[:-1] == ledger
        assert conn.execute("SELECT quantity,updated_at,revision FROM inventory").fetchone() == (7, STAMP, 0)
        assert conn.execute("SELECT COUNT(*) FROM stock_corrections").fetchone() == (0,)
    with closing(sqlite3.connect(backup)) as conn:
        assert capture(conn) == before
    assert migrate_to_nine(schema8, tmp_path / "unused.db") == []
    assert not (tmp_path / "unused.db").exists()


@pytest.mark.parametrize("quantity", [1.5, "invalid"])
def test_e92_invalid_legacy_stock(schema8, tmp_path, quantity):
    with closing(sqlite3.connect(schema8)) as conn, conn:
        conn.execute("UPDATE inventory SET quantity=?", (quantity,))
    backup = tmp_path / "failed9.db"
    with pytest.raises(migrations.MigrationError, match="Invalid historical inventory"):
        migrate_to_nine(schema8, backup)
    assert migrations.inspect(schema8) == migrations.inspect(backup) == 8


@pytest.mark.parametrize("changes", [
    {"correction_id": None}, {"correction_id": "bad"}, {"old_quantity": -1},
    {"new_quantity": 1.5}, {"new_quantity": 7}, {"old_revision": -1},
    {"new_revision": 2}, {"old_revision": 2**63-1, "new_revision": 2**63-1},
    {"reason_code": "UNKNOWN"}, {"reason": " \t"}, {"operator_id": ""},
    {"applied_at": "bad"}, {"device_id": "missing"}, {"product_id": "missing"},
    {"related_conflict_id": 1}, {"related_gap_id": 1},
])
def test_e92_invalid_correction(stock_db, changes):
    with pytest.raises(sqlite3.IntegrityError), stock_db:
        _insert(stock_db, **changes)


@pytest.mark.parametrize("sql", [
    "UPDATE stock_corrections SET notes='changed'",
    "DELETE FROM stock_corrections",
    "INSERT OR REPLACE INTO stock_corrections SELECT * FROM stock_corrections",
    "INSERT OR IGNORE INTO stock_corrections SELECT * FROM stock_corrections",
])
def test_e92_immutable(stock_db, sql):
    with stock_db:
        _insert(stock_db)
    before = stock_db.execute("SELECT * FROM stock_corrections").fetchall()
    with pytest.raises(sqlite3.IntegrityError), stock_db:
        stock_db.execute(sql)
    assert stock_db.execute("SELECT * FROM stock_corrections").fetchall() == before


@pytest.mark.parametrize("quantity", [1.5, "invalid", -1])
def test_e92_quantity_guard(stock_db, quantity):
    with pytest.raises(sqlite3.IntegrityError), stock_db:
        stock_db.execute("UPDATE inventory SET quantity=?", (quantity,))


def test_e92_backfill_rollback(schema8, tmp_path, monkeypatch):
    def fail(conn):
        raise migrations.MigrationError("Injected stock backfill failure")

    monkeypatch.setattr(migrations, "_validate_stock_backfill", fail)
    backup = tmp_path / "failed9.db"
    with pytest.raises(migrations.MigrationError, match="Injected stock"):
        migrate_to_nine(schema8, backup)
    assert migrations.inspect(schema8) == migrations.inspect(backup) == 8
    with closing(sqlite3.connect(schema8)) as conn, closing(sqlite3.connect(backup)) as saved:
        assert capture(conn) == capture(saved)


def _seed_references(conn, device="MTA-001"):
    event_id = f"{device}-E0000000003"
    conn.execute(
        "INSERT INTO events(event_id,device_id,event_type,created_at,data,api_version,"
        "event_seq,boot_id,boot_seq,uptime_ms,device_time) "
        "VALUES (?,?,'LOAD',?,'{}',2,3,?,1,0,?)",
        (event_id, device, STAMP, "a" * 32, STAMP),
    )
    conn.execute(
        "INSERT INTO event_sequence_gaps(gap_id,device_id,seq_from,seq_to,detected_at,detected_by_event_id) "
        "VALUES (1,?,1,2,?,?)", (device, STAMP, event_id),
    )
    conn.execute(
        "INSERT INTO event_conflicts(conflict_id,device_id,conflict_type,event_id,original_event_id,"
        "original_payload,incoming_payload,conflict_hash,first_seen_at,last_seen_at) "
        "VALUES (1,?,'EVENT_ID_CONFLICT',?,?,'{}','{}',?,?,?)",
        (device, event_id, event_id, "a" * 64, STAMP, STAMP),
    )


@pytest.mark.parametrize("phase", ["ddl", "commit"])
def test_e92_transaction_failure(schema8, tmp_path, monkeypatch, phase):
    def snapshot(path):
        with closing(sqlite3.connect(path)) as conn:
            return capture(conn), migrations._ledger(conn), migrations._sequences(conn), migrations._schema(conn)

    before = snapshot(schema8)
    original = migrations._apply_one

    def apply(conn, migration, *args):
        if phase == "ddl":
            migrations._execute_script(conn, migration.sql.split("CREATE TABLE stock_corrections", 1)[0])
            raise sqlite3.OperationalError("Injected DDL interruption")
        original(conn, migration, *args)

        def authorizer(action, arg1, arg2, database, trigger):
            if action == sqlite3.SQLITE_TRANSACTION and arg1 == "COMMIT":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        conn.set_authorizer(authorizer)

    monkeypatch.setattr(migrations, "_apply_one", apply)
    backup = tmp_path / "failed9.db"
    with pytest.raises(sqlite3.DatabaseError):
        migrate_to_nine(schema8, backup)
    assert migrations.inspect(schema8) == migrations.inspect(backup) == 8
    assert snapshot(schema8) == snapshot(backup) == before
    monkeypatch.setattr(migrations, "_apply_one", original)
    assert migrate_to_nine(schema8, tmp_path / "retry9.db") == [9]
    assert migrations.inspect(schema8) == 9


@pytest.mark.parametrize("field", ["related_conflict_id", "related_gap_id"])
def test_e92_cross_device_reference(stock_db, field):
    with stock_db:
        _seed_references(stock_db, "MTA-002")
    with pytest.raises(sqlite3.IntegrityError, match="Invalid stock correction reference"), stock_db:
        _insert(stock_db, **{field: 1})
    assert stock_db.execute("SELECT COUNT(*) FROM stock_corrections").fetchone() == (0,)


@pytest.mark.parametrize("foreign_keys", [0, 1])
@pytest.mark.parametrize("sql", [
    "UPDATE event_conflicts SET device_id='MTA-002'",
    "UPDATE event_conflicts SET conflict_id=2",
    "DELETE FROM event_conflicts",
    "INSERT OR REPLACE INTO event_conflicts SELECT * FROM event_conflicts",
    "UPDATE event_sequence_gaps SET device_id='MTA-002'",
    "UPDATE event_sequence_gaps SET gap_id=2",
    "DELETE FROM event_sequence_gaps",
    "INSERT OR REPLACE INTO event_sequence_gaps SELECT * FROM event_sequence_gaps",
])
def test_e92_parent_identity(stock_db, foreign_keys, sql):
    with stock_db:
        _seed_references(stock_db)
        _insert(stock_db, related_conflict_id=1, related_gap_id=1)
    stock_db.execute(f"PRAGMA foreign_keys={foreign_keys}")
    before = capture(stock_db)
    with pytest.raises(sqlite3.IntegrityError), stock_db:
        stock_db.execute(sql)
    assert capture(stock_db) == before


def test_e92_populated_inspection_and_repeat(stock_db, schema8, tmp_path):
    with stock_db:
        _seed_references(stock_db)
        _insert(stock_db, related_conflict_id=1, related_gap_id=1)
        stock_db.execute("UPDATE inventory SET quantity=6,revision=1")
        stock_db.execute("UPDATE event_conflicts SET occurrence_count=2,status='UNDER_REVIEW'")
    before = capture(stock_db)
    assert migrations.inspect(schema8) == 9
    assert migrate_to_nine(schema8, tmp_path / "unused9.db") == []
    assert not (tmp_path / "unused9.db").exists()
    assert capture(stock_db) == before


def test_e92_revision_overflow(stock_db):
    with stock_db:
        stock_db.execute("UPDATE inventory SET revision=?", (2**63 - 1,))
    with pytest.raises(sqlite3.IntegrityError), stock_db:
        stock_db.execute("UPDATE inventory SET revision=revision+1,quantity=6")
    assert stock_db.execute("SELECT quantity,revision FROM inventory").fetchone() == (7, 2**63 - 1)


@pytest.mark.parametrize("foreign_keys", [0, 1])
@pytest.mark.parametrize("recursive_triggers", [0, 1])
@pytest.mark.parametrize("alias", ["conflict_id", "rowid", "_rowid_", "oid"])
@pytest.mark.parametrize("operation", ["move", "replace"])
def test_e92_f02_conflict_identity_alias(stock_db, foreign_keys, recursive_triggers, alias, operation):
    with stock_db:
        _seed_references(stock_db)
        stock_db.execute(
            "INSERT INTO event_conflicts(conflict_id,device_id,conflict_type,event_id,original_event_id,"
            "original_payload,incoming_payload,conflict_hash,first_seen_at,last_seen_at) "
            "SELECT 2,'MTA-002',conflict_type,event_id,original_event_id,"
            "original_payload,incoming_payload,conflict_hash,first_seen_at,last_seen_at "
            "FROM event_conflicts WHERE conflict_id=1"
        )
        _insert(stock_db, related_conflict_id=1)
    stock_db.execute(f"PRAGMA foreign_keys={foreign_keys}")
    stock_db.execute(f"PRAGMA recursive_triggers={recursive_triggers}")
    before = capture(stock_db)
    sql = (
        f"UPDATE event_conflicts SET {alias}=3 WHERE conflict_id=1"
        if operation == "move"
        else f"UPDATE OR REPLACE event_conflicts SET {alias}=1 WHERE conflict_id=2"
    )
    with pytest.raises(sqlite3.IntegrityError, match="Referenced conflict identity"), stock_db:
        stock_db.execute(sql)
    assert capture(stock_db) == before


@pytest.mark.parametrize("foreign_keys", [0, 1])
@pytest.mark.parametrize("recursive_triggers", [0, 1])
@pytest.mark.parametrize("alias", ["rowid", "_rowid_", "oid"])
@pytest.mark.parametrize("operation", ["move", "replace"])
def test_e92_gap_identity_alias(stock_db, foreign_keys, recursive_triggers, alias, operation):
    with stock_db:
        _seed_references(stock_db)
        event_id = "MTA-002-E0000000003"
        stock_db.execute(
            "INSERT INTO events(event_id,device_id,event_type,created_at,data,api_version,"
            "event_seq,boot_id,boot_seq,uptime_ms,device_time) "
            "VALUES (?,'MTA-002','LOAD',?,'{}',2,3,?,1,0,?)",
            (event_id, STAMP, "a" * 32, STAMP),
        )
        stock_db.execute(
            "INSERT INTO event_sequence_gaps(gap_id,device_id,seq_from,seq_to,detected_at,detected_by_event_id) "
            "VALUES (2,'MTA-002',1,2,?,?)", (STAMP, event_id),
        )
        _insert(stock_db, related_gap_id=1)
    stock_db.execute(f"PRAGMA foreign_keys={foreign_keys}")
    stock_db.execute(f"PRAGMA recursive_triggers={recursive_triggers}")
    before = capture(stock_db)
    sql = (
        f"UPDATE event_sequence_gaps SET {alias}=3 WHERE gap_id=1"
        if operation == "move"
        else f"UPDATE OR REPLACE event_sequence_gaps SET {alias}=1 WHERE gap_id=2"
    )
    with pytest.raises(sqlite3.IntegrityError, match="Gap identity is immutable"), stock_db:
        stock_db.execute(sql)
    assert capture(stock_db) == before


@pytest.mark.parametrize("changes", [
    {"applied_at": "2026-02-30T05:00:00.000000Z"},
    {"reason": "\u2003"},
    {"operator_id": "\u2003"},
])
def test_e92_noop_apply_semantic_check(stock_db, schema8, tmp_path, changes):
    with stock_db:
        _insert(stock_db, **changes)
    before = schema8.read_bytes()
    backup = tmp_path / "unused-invalid.db"
    with pytest.raises(migrations.MigrationError, match="Invalid stock correction metadata"):
        migrations.inspect(schema8)
    with pytest.raises(migrations.MigrationError, match="Invalid stock correction metadata"):
        migrate_to_nine(schema8, backup)
    assert not backup.exists()
    assert schema8.read_bytes() == before


@pytest.fixture
def schema10(schema8, tmp_path):
    migrate_to_nine(schema8, tmp_path / "before9.db")
    with closing(sqlite3.connect(schema8)) as conn, conn:
        conn.execute("PRAGMA foreign_keys=ON")
        _seed_references(conn)
        _insert(conn, related_conflict_id=1, related_gap_id=1, notes="Original notes")
        _insert(conn, correction_id="550e8400-e29b-41d4-a716-446655440001",
                old_quantity=6, new_quantity=8, old_revision=1, new_revision=2)
        conn.execute("UPDATE inventory SET quantity=8,revision=2")
    backup = tmp_path / "before10.db"
    assert migrations.apply_pending(schema8, backup) == [10]
    assert migrations.inspect(schema8) == 10
    assert migrations.inspect(backup) == 9
    return schema8, backup


def test_f04_preservation(schema10, tmp_path):
    path, backup = schema10
    with closing(sqlite3.connect(path)) as conn, closing(sqlite3.connect(backup)) as saved:
        assert capture(conn) == capture(saved)
        assert migrations._ledger(conn)[:-1] == migrations._ledger(saved)
        assert migrations._sequences(conn) == migrations._sequences(saved)
        assert conn.execute("SELECT COUNT(*) FROM stock_corrections").fetchone() == (2,)
        assert conn.execute("SELECT wr FROM pragma_table_list WHERE name='stock_corrections'").fetchone() == (1,)
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert migrations.apply_pending(path, tmp_path / "unused10.db") == []
    assert not (tmp_path / "unused10.db").exists()


@pytest.mark.parametrize("recursive", [0, 1])
@pytest.mark.parametrize("foreign_keys", [0, 1])
@pytest.mark.parametrize("alias", ["rowid", "_rowid_", "oid"])
def test_f04_rowid_blocked(schema10, recursive, foreign_keys, alias):
    path, _ = schema10
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(f"PRAGMA recursive_triggers={recursive}")
        conn.execute(f"PRAGMA foreign_keys={foreign_keys}")
        before = capture(conn)
        with pytest.raises(sqlite3.OperationalError, match="no column named"), conn:
            conn.execute(
                f"INSERT OR REPLACE INTO stock_corrections({alias},correction_id) VALUES (?,?)",
                (1, "550e8400-e29b-41d4-a716-446655440002"),
            )
        assert capture(conn) == before


@pytest.mark.parametrize("recursive", [0, 1])
@pytest.mark.parametrize("sql", [
    "UPDATE stock_corrections SET notes='changed'",
    "DELETE FROM stock_corrections",
    "INSERT OR REPLACE INTO stock_corrections SELECT * FROM stock_corrections",
    "INSERT OR IGNORE INTO stock_corrections SELECT * FROM stock_corrections",
    "UPDATE event_conflicts SET conflict_id=3",
    "DELETE FROM event_conflicts",
    "INSERT OR REPLACE INTO event_conflicts SELECT * FROM event_conflicts",
    "UPDATE event_sequence_gaps SET gap_id=3",
    "DELETE FROM event_sequence_gaps",
])
def test_f04_preserved_guards(schema10, recursive, sql):
    path, _ = schema10
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(f"PRAGMA recursive_triggers={recursive}")
        conn.execute("PRAGMA foreign_keys=OFF")
        before = capture(conn)
        with pytest.raises(sqlite3.IntegrityError), conn:
            conn.execute(sql)
        assert capture(conn) == before


@pytest.mark.parametrize("phase", ["ddl", "commit"])
def test_f04_transaction_failure(schema8, tmp_path, monkeypatch, phase):
    migrate_to_nine(schema8, tmp_path / "before9.db")
    with closing(sqlite3.connect(schema8)) as conn, conn:
        _insert(conn)
    def snapshot(path):
        with closing(sqlite3.connect(path)) as conn:
            return capture(conn), migrations._ledger(conn), migrations._schema(conn), migrations._sequences(conn)

    before = snapshot(schema8)
    original = migrations._apply_one

    def apply(conn, migration, *args):
        if phase == "ddl":
            migrations._execute_script(conn, migration.sql.split("ALTER TABLE stock_corrections_new", 1)[0])
            raise sqlite3.OperationalError("Injected rebuild interruption")
        original(conn, migration, *args)

        def authorizer(action, arg1, arg2, database, trigger):
            if action == sqlite3.SQLITE_TRANSACTION and arg1 == "COMMIT":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        conn.set_authorizer(authorizer)

    monkeypatch.setattr(migrations, "_apply_one", apply)
    backup = tmp_path / "failed10.db"
    with pytest.raises(sqlite3.DatabaseError):
        migrations.apply_pending(schema8, backup)
    assert migrations.inspect(schema8) == migrations.inspect(backup) == 9
    assert snapshot(schema8) == snapshot(backup) == before
    monkeypatch.setattr(migrations, "_apply_one", original)
    assert migrations.apply_pending(schema8, tmp_path / "retry10.db") == [10]
    assert migrations.inspect(schema8) == 10
