"""E9.2 storage-only checks, without enabling schema 9 for HTTP."""

import sqlite3
from contextlib import closing

import pytest
from schema_fixtures import migrate_to_eight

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
    assert migrations.apply_pending(schema8, tmp_path / "before9.db") == [9]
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
    assert migrations.apply_pending(schema8, backup) == [9]
    assert migrations.inspect(schema8) == 9
    assert migrations.inspect(backup) == 8
    with closing(sqlite3.connect(schema8)) as conn:
        assert not differences(conn, before)
        assert migrations._ledger(conn)[:-1] == ledger
        assert conn.execute("SELECT quantity,updated_at,revision FROM inventory").fetchone() == (7, STAMP, 0)
        assert conn.execute("SELECT COUNT(*) FROM stock_corrections").fetchone() == (0,)
    with closing(sqlite3.connect(backup)) as conn:
        assert capture(conn) == before
    assert migrations.apply_pending(schema8, tmp_path / "unused.db") == []
    assert not (tmp_path / "unused.db").exists()


@pytest.mark.parametrize("quantity", [1.5, "invalid"])
def test_e92_invalid_legacy_stock(schema8, tmp_path, quantity):
    with closing(sqlite3.connect(schema8)) as conn, conn:
        conn.execute("UPDATE inventory SET quantity=?", (quantity,))
    backup = tmp_path / "failed9.db"
    with pytest.raises(migrations.MigrationError, match="Invalid historical inventory"):
        migrations.apply_pending(schema8, backup)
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
        migrations.apply_pending(schema8, backup)
    assert migrations.inspect(schema8) == migrations.inspect(backup) == 8
    with closing(sqlite3.connect(schema8)) as conn, closing(sqlite3.connect(backup)) as saved:
        assert capture(conn) == capture(saved)
