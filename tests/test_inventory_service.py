"""IS-01 tests on isolated copies of the packaged operational schema."""

import inspect
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest
from fastapi import HTTPException
from schema_fixtures import (
    migrate_to_eight,
    migrate_to_nine,
    migrate_to_seven,
    migrate_to_six,
)

from mta_project.maintenance import migrations
from mta_project.maintenance.integrity import capture
from mta_project.models import DeviceEvent, Heartbeat
from mta_project.services import events
from mta_project.services.heartbeat import process_heartbeat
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
            migrate_to_nine(path, tmp_path / "before.db")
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


# IS-02: direct service calls on disposable schema 9; no HTTP startup bypass.
def _commercial(kind, event_id="E1", quantity=2):
    data = (
        {"product_id": "COLA", "price": 150, "payment": "SUCCESS", "dispense": "SUCCESS"}
        if kind == "SALE" else {"product_id": "COLA", "quantity": quantity}
    )
    return DeviceEvent(
        event_id=event_id, device_id=KEY[0], event_type=kind,
        session_id="S1" if kind == "SALE" else None,
        created_at=datetime.fromisoformat(NOW), data=data,
    )


@pytest.fixture
def commercial_db(make_db, monkeypatch):
    def make(version):
        path = make_db(version)
        monkeypatch.setenv("MTA_DB_PATH", str(path))
        monkeypatch.setattr(events, "server_received_at", lambda: NOW)
        return path
    return make


@pytest.mark.parametrize("kind,quantity", [("SALE", 6), ("LOAD", 9), ("UNLOAD", 5)])
def test_commercial_revision_and_retry(commercial_db, kind, quantity):
    path = commercial_db(9)
    event = _commercial(kind)
    assert events.process_event(event) == {"status": "accepted", "event_id": "E1"}
    assert events.process_event(event) == {"status": "already_accepted", "event_id": "E1"}
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT quantity,revision,updated_at FROM inventory").fetchone() == (
            quantity, 1, NOW,
        )
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone() == (1,)
        assert conn.execute("SELECT COUNT(*) FROM sales").fetchone() == (int(kind == "SALE"),)
        assert conn.execute("SELECT COUNT(*) FROM stock_corrections").fetchone() == (0,)


@pytest.mark.parametrize("kind,initial,reason", [
    ("SALE", 0, "Product not found or inventory is empty"),
    ("LOAD", INTEGER_MAX, "Inventory record unavailable or integer range exceeded"),
    ("UNLOAD", 1, "Product not found or insufficient inventory"),
])
@pytest.mark.parametrize("version", [6, 8, 9])
def test_commercial_rejection_compatibility(commercial_db, kind, initial, reason, version):
    path = commercial_db(version)
    with closing(sqlite3.connect(path)) as conn:
        with conn:
            conn.execute("UPDATE inventory SET quantity=?", (initial,))
        before = capture(conn)
        with pytest.raises(HTTPException) as exc:
            events.process_event(_commercial(kind))
        assert exc.value.status_code == 400
        assert exc.value.detail == {"status": "bad_request", "event_id": None, "reason": reason}
        assert capture(conn) == before


@pytest.mark.parametrize("kind", ["SALE", "LOAD", "UNLOAD"])
def test_commercial_revision_overflow(commercial_db, kind):
    path = commercial_db(9)
    with closing(sqlite3.connect(path)) as conn:
        with conn:
            conn.execute("UPDATE inventory SET revision=?", (INTEGER_MAX,))
        before = capture(conn)
        with pytest.raises(HTTPException) as exc:
            events.process_event(_commercial(kind))
        assert exc.value.status_code == 503
        assert exc.value.detail == "Database temporarily unavailable"
        assert capture(conn) == before


@pytest.mark.parametrize("kind", ["SALE", "LOAD", "UNLOAD"])
def test_commercial_inventory_failure_rollback(commercial_db, monkeypatch, kind):
    path = commercial_db(9)
    original = events.apply_delta

    def fail_after_write(*args, **kwargs):
        original(*args, **kwargs)
        raise sqlite3.OperationalError("Injected failure after stock write")

    monkeypatch.setattr(events, "apply_delta", fail_after_write)
    with closing(sqlite3.connect(path)) as conn:
        before = capture(conn)
        with pytest.raises(HTTPException) as exc:
            events.process_event(_commercial(kind))
        assert exc.value.status_code == 503
        assert capture(conn) == before
    monkeypatch.setattr(events, "apply_delta", original)
    assert events.process_event(_commercial(kind))["status"] == "accepted"


def test_commercial_clock_and_heartbeat(commercial_db, monkeypatch):
    path = commercial_db(9)
    monkeypatch.setattr(events, "server_received_at", lambda: LATER)
    events.process_event(_commercial("LOAD"))
    monkeypatch.setattr(events, "server_received_at", lambda: NOW)
    events.process_event(_commercial("UNLOAD", "E2"))
    process_heartbeat(Heartbeat(device_id=KEY[0], state="IDLE", active_error="NONE"))
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT quantity,revision,updated_at FROM inventory").fetchone() == (7, 2, LATER)
        assert conn.execute("SELECT received_at FROM events WHERE event_id='E2'").fetchone() == (NOW,)


def test_commercial_projection_delegation():
    source = inspect.getsource(events.apply_commercial_projection)
    assert "apply_delta(" in source
    assert "UPDATE inventory" not in inspect.getsource(events)
