"""IS-01 tests on isolated copies of the packaged operational schema."""

import sqlite3
from contextlib import closing

import pytest
from schema_fixtures import migrate_to_six, migrate_to_seven, migrate_to_eight

from mta_project.maintenance import migrations
from mta_project.maintenance.integrity import capture
from mta_project.services.inventory import (
    INTEGER_MAX,
    InventoryError,
    InventoryState,
    apply_absolute,
    apply_delta,
    read_inventory,
)

NOW = "2026-12-08T05:00:00.000000Z"
LATER = "2026-12-08T06:00:00.000000Z"
KEY = ("MTA-001", "COLA")


@pytest.fixture
def make_db(tmp_path):
    def make(version):
        path = tmp_path / "inventory.db"
        with closing(sqlite3.connect(path)) as conn, conn:
            for name in migrations.BASELINE_FILES:
                conn.executescript((migrations.RESOURCE_ROOT / name).read_text(encoding="utf-8"))
            conn.execute("INSERT INTO devices(device_id) VALUES ('MTA-001'),('MTA-002')")
            conn.execute("INSERT INTO products(product_id) VALUES ('COLA')")
            conn.execute("INSERT INTO inventory VALUES ('MTA-001','COLA',7)")
        if version:
            migrations.apply_baseline(path, tmp_path / "baseline.db")
        if version in (6, 7, 8):
            migrate = {6: migrate_to_six, 7: migrate_to_seven, 8: migrate_to_eight}[version]
            migrate(path, tmp_path / "before.db")
        elif version == 9:
            migrations.apply_pending(path, tmp_path / "before.db")
        assert migrations.inspect(path) == version
        return path
    return make


@pytest.fixture
def cur9(make_db):
    with closing(sqlite3.connect(make_db(9))) as conn, closing(conn.cursor()) as cur:
        conn.execute("PRAGMA foreign_keys=ON")
        yield cur


def _absolute(cur, **changes):
    values = {"expected_quantity": 7, "expected_revision": 0, "new_quantity": 4, "timestamp": NOW}
    values.update(changes)
    return apply_absolute(cur, *KEY, **values)


@pytest.mark.parametrize("version", [0, 1, 6, 7, 8, 9])
@pytest.mark.parametrize("delta", [-2, 3])
def test_delta_layout(make_db, version, delta):
    with closing(sqlite3.connect(make_db(version))) as conn, closing(conn.cursor()) as cur:
        before = InventoryState(*KEY, 7, 0 if version == 9 else None, None)
        assert read_inventory(cur, *KEY) == before
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            change = apply_delta(cur, *KEY, delta, timestamp=NOW)
            assert conn.in_transaction
            assert change.before == before
            assert change.after == InventoryState(
                *KEY, 7 + delta, 1 if version == 9 else None, NOW if version >= 7 else None,
            )
            assert change.delta == delta
        assert read_inventory(cur, *KEY) == change.after


@pytest.mark.parametrize("version", [0, 1, 6, 7, 8])
def test_absolute_legacy_rejected(make_db, version):
    with closing(sqlite3.connect(make_db(version))) as conn, closing(conn.cursor()) as cur, conn:
        conn.execute("BEGIN IMMEDIATE")
        with pytest.raises(InventoryError, match="unsupported_schema"):
            _absolute(cur)
        assert read_inventory(cur, *KEY).quantity == 7


def test_absolute_and_clock(cur9):
    with cur9.connection:
        cur9.execute("BEGIN IMMEDIATE")
        first = apply_delta(cur9, *KEY, 1, timestamp=LATER)
        second = _absolute(cur9, expected_quantity=8, expected_revision=1)
        assert second.before == first.after
        assert second.after == InventoryState(*KEY, 4, 2, LATER)
        assert second.delta == -4


@pytest.mark.parametrize("changes,code", [
    ({"expected_quantity": 6}, "stale_inventory"),
    ({"expected_revision": 1}, "stale_inventory"),
    ({"new_quantity": 7}, "no_change"),
    ({"new_quantity": -1}, "invalid_parameters"),
    ({"new_quantity": INTEGER_MAX + 1}, "invalid_parameters"),
    ({"new_quantity": True}, "invalid_parameters"),
    ({"expected_quantity": 7.0}, "invalid_parameters"),
    ({"expected_revision": False}, "invalid_parameters"),
])
def test_absolute_rejection(cur9, changes, code):
    with cur9.connection:
        cur9.execute("BEGIN IMMEDIATE")
        before = read_inventory(cur9, *KEY)
        with pytest.raises(InventoryError, match=code):
            _absolute(cur9, **changes)
        assert read_inventory(cur9, *KEY) == before


@pytest.mark.parametrize("delta,code", [
    (-8, "quantity_out_of_range"), (INTEGER_MAX, "quantity_out_of_range"),
    (0, "invalid_parameters"), (True, "invalid_parameters"), (1.5, "invalid_parameters"),
    ("1", "invalid_parameters"), (INTEGER_MAX + 1, "invalid_parameters"),
])
def test_delta_rejection(cur9, delta, code):
    with cur9.connection:
        cur9.execute("BEGIN IMMEDIATE")
        before = read_inventory(cur9, *KEY)
        with pytest.raises(InventoryError, match=code):
            apply_delta(cur9, *KEY, delta, timestamp=NOW)
        assert read_inventory(cur9, *KEY) == before


@pytest.mark.parametrize("operation", ["delta", "absolute"])
def test_revision_overflow(cur9, operation):
    with cur9.connection:
        cur9.execute("BEGIN IMMEDIATE")
        cur9.execute("UPDATE inventory SET revision=?", (INTEGER_MAX,))
        before = read_inventory(cur9, *KEY)
        with pytest.raises(InventoryError, match="revision_overflow"):
            if operation == "delta":
                apply_delta(cur9, *KEY, 1, timestamp=NOW)
            else:
                _absolute(cur9, expected_revision=INTEGER_MAX)
        assert read_inventory(cur9, *KEY) == before


@pytest.mark.parametrize("operation", ["read", "delta", "absolute"])
def test_missing_position(cur9, operation):
    with cur9.connection:
        cur9.execute("BEGIN IMMEDIATE")
        with pytest.raises(InventoryError, match="inventory_not_found"):
            if operation == "read":
                read_inventory(cur9, "MTA-002", "COLA")
            elif operation == "delta":
                apply_delta(cur9, "MTA-002", "COLA", 1, timestamp=NOW)
            else:
                apply_absolute(cur9, "MTA-002", "COLA", expected_quantity=0,
                               expected_revision=0, new_quantity=1, timestamp=NOW)
        assert cur9.execute("SELECT COUNT(*) FROM inventory").fetchone() == (1,)


@pytest.mark.parametrize("operation", ["delta", "absolute"])
def test_requires_transaction(cur9, operation):
    with pytest.raises(RuntimeError, match="caller transaction"):
        if operation == "delta":
            apply_delta(cur9, *KEY, 1, timestamp=NOW)
        else:
            _absolute(cur9)
    assert not cur9.connection.in_transaction


def test_aba(cur9):
    with cur9.connection:
        cur9.execute("BEGIN IMMEDIATE")
        apply_delta(cur9, *KEY, 1, timestamp=NOW)
        apply_delta(cur9, *KEY, -1, timestamp=NOW)
        with pytest.raises(InventoryError, match="stale_inventory"):
            _absolute(cur9)
        assert read_inventory(cur9, *KEY) == InventoryState(*KEY, 7, 2, NOW)


def test_caller_rollback_and_isolation(cur9):
    before = capture(cur9.connection)
    with pytest.raises(RuntimeError, match="caller abort"), cur9.connection:
        cur9.execute("BEGIN IMMEDIATE")
        _absolute(cur9)
        after = capture(cur9.connection)
        assert {k for k in before if before[k] != after[k]} == {"inventory"}
        raise RuntimeError("caller abort")
    assert capture(cur9.connection) == before


@pytest.mark.parametrize("quantity", [0, INTEGER_MAX])
def test_quantity_boundary(cur9, quantity):
    with cur9.connection:
        cur9.execute("BEGIN IMMEDIATE")
        assert _absolute(cur9, new_quantity=quantity).after.quantity == quantity
