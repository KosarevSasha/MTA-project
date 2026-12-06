"""E8.5 commercial time integration on disposable schema 7."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime

import pytest
from fastapi import HTTPException

from mta_project.maintenance.migrations import (
    BASELINE_FILES,
    ROOT,
    apply_baseline,
    apply_pending,
)
from mta_project.models import DeviceEvent
from mta_project.services import events
from mta_project.services.event_sequence import (
    SequenceMetadata,
    plan_sequence,
    record_sequence,
)

RECEIPT = "2026-12-06T12:00:00.000000Z"
EARLIER = "2026-12-06T11:00:00.000000Z"
OCCURRENCE = "2026-12-05T08:00:00.000000Z"
SALE = {"product_id": "COLA", "price": 150, "payment": "SUCCESS", "dispense": "SUCCESS"}


@pytest.fixture
def timed_db(tmp_path, monkeypatch):
    path = tmp_path / "time.db"
    with closing(sqlite3.connect(path)) as conn, conn:
        for name in BASELINE_FILES:
            conn.executescript((ROOT / name).read_text(encoding="utf-8"))
        conn.execute("INSERT INTO devices (device_id) VALUES ('MTA-001')")
        conn.execute("INSERT INTO products (product_id) VALUES ('COLA')")
        conn.execute("INSERT INTO inventory (device_id,product_id,quantity) VALUES ('MTA-001','COLA',5)")
    apply_baseline(path, tmp_path / "baseline.db")
    assert apply_pending(path, tmp_path / "before.db") == [2, 3, 4, 5, 6, 7]
    monkeypatch.setenv("MTA_DB_PATH", str(path))
    monkeypatch.setattr(events, "server_received_at", lambda: RECEIPT)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        yield conn


def _event(kind="SALE", event_id="E1", quantity=2):
    return DeviceEvent(
        event_id=event_id, device_id="MTA-001", event_type=kind,
        session_id="S1" if kind == "SALE" else None,
        created_at=datetime(2026, 12, 5, 8, tzinfo=UTC),
        data=SALE if kind == "SALE" else {"product_id": "COLA", "quantity": quantity},
    )


@pytest.mark.parametrize(("kind", "quantity"), [("SALE", 4), ("LOAD", 7), ("UNLOAD", 3)])
def test_e851_v1_times(timed_db, monkeypatch, kind, quantity):
    event = _event(kind)
    assert events.process_event(event)["status"] == "accepted"
    assert timed_db.execute("SELECT created_at,device_time,received_at FROM events").fetchone() == (
        OCCURRENCE, OCCURRENCE, RECEIPT,
    )
    assert timed_db.execute("SELECT quantity,updated_at FROM inventory").fetchone() == (quantity, RECEIPT)
    if kind == "SALE":
        assert timed_db.execute("SELECT sold_at,received_at FROM sales").fetchone() == (OCCURRENCE, RECEIPT)
    monkeypatch.setattr(events, "server_received_at", lambda: EARLIER)
    assert events.process_event(event)["status"] == "already_accepted"
    assert timed_db.execute("SELECT received_at FROM events").fetchone() == (RECEIPT,)
    assert timed_db.execute("SELECT quantity,updated_at FROM inventory").fetchone() == (quantity, RECEIPT)


def test_e851_clock_regression(timed_db, monkeypatch):
    events.process_event(_event("LOAD"))
    monkeypatch.setattr(events, "server_received_at", lambda: EARLIER)
    events.process_event(_event("UNLOAD", "E2"))
    assert timed_db.execute("SELECT received_at FROM events WHERE event_id='E2'").fetchone() == (EARLIER,)
    assert timed_db.execute("SELECT quantity,updated_at FROM inventory").fetchone() == (5, RECEIPT)


def test_e851_failed_sale(timed_db):
    with timed_db:
        timed_db.execute("UPDATE inventory SET quantity=0")
    with pytest.raises(HTTPException) as exc:
        events.process_event(_event())
    assert exc.value.status_code == 400
    assert timed_db.execute("SELECT COUNT(*) FROM events").fetchone() == (0,)
    assert timed_db.execute("SELECT COUNT(*) FROM sales").fetchone() == (0,)
    assert timed_db.execute("SELECT quantity,updated_at FROM inventory").fetchone() == (0, None)


def test_e851_conflicting_receipt_unchanged(timed_db, monkeypatch):
    events.process_event(_event())
    monkeypatch.setattr(events, "server_received_at", lambda: EARLIER)
    changed = _event()
    changed.data = {**SALE, "price": 151}
    with pytest.raises(HTTPException) as exc:
        events.process_event(changed)
    assert exc.value.status_code == 409
    assert timed_db.execute("SELECT price,received_at FROM sales").fetchone() == (150, RECEIPT)
    assert timed_db.execute("SELECT quantity,updated_at FROM inventory").fetchone() == (4, RECEIPT)


@pytest.mark.parametrize("occurrence", [None, OCCURRENCE])
def test_e851_internal_v2_projection(timed_db, occurrence):
    meta = SequenceMetadata(100, "a" * 32, 1, 0)
    event_id = meta.event_id("MTA-001")
    with timed_db, closing(timed_db.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        plan = plan_sequence(cur, "MTA-001", meta)
        cur.execute(
            "INSERT INTO events (event_id,device_id,event_type,session_id,created_at,data,"
            "api_version,event_seq,boot_id,boot_seq,uptime_ms,device_time,received_at) "
            "VALUES (?,'MTA-001','SALE','S1',?,'{}',2,100,?,1,0,?,?)",
            (event_id, occurrence, meta.boot_id, occurrence, RECEIPT),
        )
        events.apply_commercial_projection(
            cur, event_id=event_id, device_id="MTA-001", event_type="SALE",
            session_id="S1", data=SALE, occurrence=occurrence, received_at=RECEIPT,
        )
        record_sequence(cur, plan, event_id, datetime.fromisoformat(RECEIPT))
    assert timed_db.execute("SELECT sold_at,received_at,price FROM sales").fetchone() == (occurrence, RECEIPT, 150)
    assert timed_db.execute("SELECT quantity,updated_at FROM inventory").fetchone() == (4, RECEIPT)
