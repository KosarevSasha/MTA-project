"""E8.5 commercial time integration on disposable schema 8."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from threading import Barrier, Event, local

import pytest
from fastapi import HTTPException
from schema_fixtures import migrate_to_eight

from mta_project.maintenance.migrations import (
    BASELINE_FILES,
    ROOT,
    MigrationError,
    apply_baseline,
    inspect,
)
from mta_project.models import DeviceEvent, Heartbeat
from mta_project.services import events, faults, monitor
from mta_project.services.event_sequence import (
    SequenceMetadata,
    plan_sequence,
    record_sequence,
)
from mta_project.services.heartbeat import process_heartbeat
from mta_project.services.monitor import read_monitor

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
    assert migrate_to_eight(path, tmp_path / "before.db") == [2, 3, 4, 5, 6, 7, 8]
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


def _fault_event(kind, event_id, code="COIN_JAM", timestamp=OCCURRENCE):
    return DeviceEvent(
        event_id=event_id, device_id="MTA-001", event_type=kind,
        created_at=datetime.fromisoformat(timestamp), data={"error_code": code},
    )


def _internal_fault(cur, number, kind, occurrence, code="COIN_JAM"):
    meta = SequenceMetadata(number, "a" * 32, 1, number)
    event_id = meta.event_id("MTA-001")
    plan = plan_sequence(cur, "MTA-001", meta)
    cur.execute(
        "INSERT INTO events (event_id,device_id,event_type,created_at,data,api_version,"
        "event_seq,boot_id,boot_seq,uptime_ms,device_time,received_at) "
        "VALUES (?,'MTA-001',?,?,'{}',2,?,?,1,?,?,?)",
        (event_id, kind, occurrence, number, meta.boot_id, number, occurrence, RECEIPT),
    )
    faults.apply_fault_projection(
        cur, event_id=event_id, device_id="MTA-001", event_type=kind,
        data={"error_code": code}, occurrence=occurrence,
    )
    record_sequence(cur, plan, event_id, datetime.fromisoformat(RECEIPT))


@pytest.mark.parametrize("occurred", [None, OCCURRENCE])
@pytest.mark.parametrize("cleared", [None, RECEIPT])
def test_e854_fault_time_matrix(timed_db, occurred, cleared):
    with timed_db, closing(timed_db.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        _internal_fault(cur, 100, "ERROR_SET", occurred)
        assert cur.execute("SELECT active_error FROM devices").fetchone() == ("COIN_JAM",)
        _internal_fault(cur, 101, "ERROR_CLEAR", cleared)
        assert cur.execute("SELECT active_error FROM devices").fetchone() == ("NONE",)
        _internal_fault(cur, 102, "ERROR_SET", None)
    assert timed_db.execute(
        "SELECT occurred_at,cleared_at,status FROM device_errors ORDER BY error_id"
    ).fetchall() == [(occurred, cleared, "CLEARED"), (None, None, "ACTIVE")]


def test_e854_v1_fault_retry(timed_db):
    first = _fault_event("ERROR_SET", "F1")
    clear = _fault_event("ERROR_CLEAR", "F2", timestamp=RECEIPT)
    assert events.process_event(first)["status"] == "accepted"
    assert events.process_event(first)["status"] == "already_accepted"
    assert events.process_event(clear)["status"] == "accepted"
    assert events.process_event(clear)["status"] == "already_accepted"
    assert timed_db.execute("SELECT status,clear_event_id FROM device_errors").fetchall() == [("CLEARED", "F2")]
    assert timed_db.execute("SELECT COUNT(*) FROM events").fetchone() == (2,)


def test_e854_reverse_time_rollback(timed_db):
    events.process_event(_fault_event("ERROR_SET", "F1", timestamp=RECEIPT))
    with pytest.raises(HTTPException) as exc:
        events.process_event(_fault_event("ERROR_CLEAR", "F2"))
    assert exc.value.status_code == 400
    assert timed_db.execute("SELECT status FROM device_errors").fetchone() == ("ACTIVE",)
    assert timed_db.execute("SELECT COUNT(*) FROM events").fetchone() == (1,)


def test_e854_heartbeat_ignores_unknown_clear(timed_db):
    with timed_db, closing(timed_db.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        _internal_fault(cur, 100, "ERROR_SET", None)
        _internal_fault(cur, 101, "ERROR_CLEAR", None)
    process_heartbeat(Heartbeat(device_id="MTA-001", state="IDLE", active_error="NONE"))
    assert timed_db.execute("SELECT active_error FROM devices").fetchone() == ("NONE",)
    with timed_db, closing(timed_db.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        _internal_fault(cur, 102, "ERROR_SET", None, "COOLING_FAIL")
    process_heartbeat(Heartbeat(device_id="MTA-001", state="IDLE", active_error="NONE"))
    assert timed_db.execute("SELECT active_error FROM devices").fetchone() == ("COOLING_FAIL",)


def test_e854_remaining_fault(timed_db):
    with timed_db, closing(timed_db.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        _internal_fault(cur, 100, "ERROR_SET", RECEIPT)
        _internal_fault(cur, 101, "ERROR_SET", None, "COOLING_FAIL")
        _internal_fault(cur, 102, "ERROR_SET", None, "DISPENSE_FAILURE")
        _internal_fault(cur, 103, "ERROR_CLEAR", None, "DISPENSE_FAILURE")
    assert timed_db.execute("SELECT active_error FROM devices").fetchone() == ("COOLING_FAIL",)


def test_e854_closed_legacy_code_not_active(timed_db):
    with timed_db, closing(timed_db.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        _internal_fault(cur, 100, "ERROR_SET", None, "OLD_CODE")
        _internal_fault(cur, 101, "ERROR_CLEAR", None, "OLD_CODE")
    with pytest.raises(HTTPException) as exc:
        events.process_event(_fault_event("ERROR_CLEAR", "F1", code="OLD_CODE"))
    assert exc.value.status_code == 400
    detail = exc.value.detail
    assert isinstance(detail, dict)
    assert detail["reason"] == "Unknown fault code"


def test_e855_legacy_monitor_shape(timed_db):
    events.process_event(_event())
    events.process_event(_fault_event("ERROR_SET", "F1"))
    result = read_monitor("MTA-001")
    assert set(result) == {"device", "inventory", "sales", "errors"}
    assert result["inventory"] == [{"product_id": "COLA", "quantity": 4}]
    assert result["sales"] == [
        {"session_id": "S1", "product_id": "COLA", "price": 150, "sold_at": OCCURRENCE},
    ]
    assert result["errors"] == [
        {"error_code": "COIN_JAM", "occurred_at": OCCURRENCE, "cleared_at": None},
    ]


def test_e855_monitor_unknown_fault(timed_db):
    with timed_db, closing(timed_db.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        _internal_fault(cur, 100, "ERROR_SET", None)
        _internal_fault(cur, 101, "ERROR_CLEAR", None)
        _internal_fault(cur, 102, "ERROR_SET", None, "COOLING_FAIL")
    result = read_monitor("MTA-001", include_time_metadata=True)
    assert result["errors"] == [
        {"error_code": "COOLING_FAIL", "occurred_at": None, "cleared_at": None, "status": "ACTIVE"},
        {"error_code": "COIN_JAM", "occurred_at": None, "cleared_at": None, "status": "CLEARED"},
    ]
    assert result["active_faults"] == [
        {"error_code": "COOLING_FAIL", "occurred_at": None, "status": "ACTIVE"},
    ]
    assert result["device"]["active_error"] == "COOLING_FAIL"


def test_e855_monitor_sales_totals(timed_db):
    events.process_event(_event())
    with timed_db, closing(timed_db.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        meta = SequenceMetadata(100, "a" * 32, 1, 0)
        event_id = meta.event_id("MTA-001")
        plan = plan_sequence(cur, "MTA-001", meta)
        cur.execute(
            "INSERT INTO events (event_id,device_id,event_type,session_id,data,api_version,"
            "event_seq,boot_id,boot_seq,uptime_ms,received_at) "
            "VALUES (?,'MTA-001','SALE','S2','{}',2,100,?,1,0,?)",
            (event_id, meta.boot_id, RECEIPT),
        )
        events.apply_commercial_projection(
            cur, event_id=event_id, device_id="MTA-001", event_type="SALE",
            session_id="S2", data=SALE, occurrence=None, received_at=RECEIPT,
        )
        record_sequence(cur, plan, event_id, datetime.fromisoformat(RECEIPT))
    result = read_monitor("MTA-001", include_time_metadata=True)
    assert result["summary"] == {
        "sale_count": 2, "revenue": 300, "unknown_time_count": 1, "unknown_time_revenue": 150,
    }
    assert result["sales"][0]["sold_at"] is None
    assert result["sales"][0]["received_at"] == RECEIPT
    assert result["inventory"] == [{"product_id": "COLA", "quantity": 3, "updated_at": RECEIPT}]
    assert read_monitor("MTA-001")["sales"][1]["sold_at"] is None


def test_e855_monitor_empty(timed_db):
    result = read_monitor("MTA-001", include_time_metadata=True)
    assert result["summary"] == {
        "sale_count": 0, "revenue": 0, "unknown_time_count": 0, "unknown_time_revenue": 0,
    }
    assert result["inventory"] == [{"product_id": "COLA", "quantity": 5, "updated_at": None}]
    assert result["active_faults"] == []


def test_e855_monitor_read_only(timed_db):
    events.process_event(_event())
    tables = ("events", "sales", "inventory", "device_errors", "devices")
    before = [timed_db.execute(f"SELECT * FROM {table}").fetchall() for table in tables]
    read_monitor("MTA-001", include_time_metadata=True)
    assert [timed_db.execute(f"SELECT * FROM {table}").fetchall() for table in tables] == before


@pytest.mark.parametrize(("occurred", "cleared", "accepted"), [
    ("2026-12-06T12:00:00+03:00", "2026-12-06T10:00:00.000000Z", True),
    ("2026-12-06T08:00:00-03:00", "2026-12-06T10:00:00.000000Z", False),
    ("2026-12-06T10:00:00.000001Z", "2026-12-06T10:00:00.000000Z", False),
    ("2026-12-06T10:00:00.000001Z", "2026-12-06T10:00:00.000001Z", True),
])
def test_e856_fault_chronology(timed_db, occurred, cleared, accepted):
    events.process_event(_fault_event("ERROR_SET", "F1"))
    with timed_db:
        timed_db.execute("UPDATE device_errors SET occurred_at=?", (occurred,))
    clear = _fault_event("ERROR_CLEAR", "F2", timestamp=cleared)
    if accepted:
        assert events.process_event(clear)["status"] == "accepted"
        assert timed_db.execute("SELECT occurred_at,cleared_at,status FROM device_errors").fetchone() == (
            occurred, cleared, "CLEARED",
        )
    else:
        with pytest.raises(HTTPException) as exc:
            events.process_event(clear)
        assert exc.value.status_code == 400
        assert timed_db.execute("SELECT occurred_at,cleared_at,status FROM device_errors").fetchone() == (
            occurred, None, "ACTIVE",
        )
        assert timed_db.execute("SELECT COUNT(*) FROM events").fetchone() == (1,)


def test_e856_sql_microsecond_guard(timed_db):
    events.process_event(_fault_event("ERROR_SET", "F1", timestamp="2026-12-06T10:00:00.000001Z"))
    events.process_event(_fault_event("ERROR_CLEAR", "F2", timestamp="2026-12-06T10:00:00.000002Z"))
    with pytest.raises(sqlite3.IntegrityError), timed_db:
        timed_db.execute("UPDATE device_errors SET cleared_at='2026-12-06T10:00:00.000000Z'")


def _race(*calls):
    barrier = Barrier(len(calls), timeout=10)

    def run(call):
        barrier.wait()
        try:
            return call()["status"]
        except HTTPException as error:
            return error.status_code

    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        futures = [pool.submit(run, call) for call in calls]
        return [future.result(timeout=20) for future in futures]


def _sale(event_id, session_id):
    event = _event(event_id=event_id)
    event.session_id = session_id
    return event


def test_ct01_duplicate_delivery(timed_db):
    results = _race(*[lambda: events.process_event(_event()) for _ in range(4)])
    assert results.count("accepted") == 1
    assert results.count("already_accepted") == 3
    assert timed_db.execute("SELECT COUNT(*) FROM events").fetchone() == (1,)
    assert timed_db.execute("SELECT COUNT(*) FROM sales").fetchone() == (1,)
    assert timed_db.execute("SELECT quantity,updated_at FROM inventory").fetchone() == (4, RECEIPT)


def test_ct02_last_can(timed_db):
    with timed_db:
        timed_db.execute("UPDATE inventory SET quantity=1")
    results = _race(
        lambda: events.process_event(_sale("E1", "S1")),
        lambda: events.process_event(_sale("E2", "S2")),
    )
    assert results.count("accepted") == 1
    assert results.count(400) == 1
    assert timed_db.execute("SELECT COUNT(*) FROM events").fetchone() == (1,)
    assert timed_db.execute("SELECT COUNT(*),SUM(price) FROM sales").fetchone() == (1, 150)
    assert timed_db.execute("SELECT quantity,updated_at FROM inventory").fetchone() == (0, RECEIPT)


def test_ct03_concurrent_load_unload(timed_db):
    results = _race(
        lambda: events.process_event(_event("LOAD", "E1", 3)),
        lambda: events.process_event(_event("UNLOAD", "E2", 2)),
    )
    assert results == ["accepted", "accepted"]
    assert timed_db.execute("SELECT COUNT(*) FROM events").fetchone() == (2,)
    assert timed_db.execute("SELECT quantity,updated_at FROM inventory").fetchone() == (6, RECEIPT)


def test_ct04_regressing_clock(timed_db, monkeypatch):
    clock = local()
    monkeypatch.setattr(events, "server_received_at", lambda: clock.value)

    def run(kind, event_id, timestamp):
        clock.value = timestamp
        return events.process_event(_event(kind, event_id))

    results = _race(
        lambda: run("LOAD", "E1", RECEIPT),
        lambda: run("UNLOAD", "E2", EARLIER),
    )
    assert results == ["accepted", "accepted"]
    assert timed_db.execute(
        "SELECT event_id,received_at FROM events ORDER BY event_id"
    ).fetchall() == [("E1", RECEIPT), ("E2", EARLIER)]
    assert timed_db.execute("SELECT quantity,updated_at FROM inventory").fetchone() == (5, RECEIPT)


def test_ct05_concurrent_fault_lifecycle(timed_db):
    events.process_event(_fault_event("ERROR_SET", "F1"))
    results = _race(
        lambda: events.process_event(_fault_event("ERROR_SET", "F2")),
        lambda: events.process_event(_fault_event("ERROR_CLEAR", "F3", timestamp=RECEIPT)),
    )
    assert results == ["accepted", "accepted"]
    rows = timed_db.execute(
        "SELECT status,clear_event_id FROM device_errors ORDER BY error_id"
    ).fetchall()
    assert rows in [[("CLEARED", "F3")], [("CLEARED", "F3"), ("ACTIVE", None)]]
    expected = "NONE" if len(rows) == 1 else "COIN_JAM"
    assert timed_db.execute("SELECT active_error FROM devices").fetchone() == (expected,)
    assert timed_db.execute("SELECT COUNT(*) FROM events").fetchone() == (3,)


def test_ct06_monitor_snapshot(timed_db, monkeypatch):
    # Enable WAL before the reader starts, so a writer can commit mid-read.
    assert timed_db.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    reading = Event()
    resume = Event()
    original = monitor.get_db_connection

    @contextmanager
    def paused_connection():
        with original() as conn:
            def trace(sql):
                if sql.startswith("SELECT session_id, product_id, price, sold_at"):
                    reading.set()
                    resume.wait(timeout=15)

            conn.set_trace_callback(trace)
            try:
                yield conn
            finally:
                conn.set_trace_callback(None)

    monkeypatch.setattr(monitor, "get_db_connection", paused_connection)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(read_monitor, "MTA-001", include_time_metadata=True)
        try:
            assert reading.wait(timeout=10)
            assert events.process_event(_event())["status"] == "accepted"
        finally:
            resume.set()
        result = future.result(timeout=20)
    assert result["inventory"][0]["quantity"] == 5
    assert result["sales"] == []
    assert result["summary"]["revenue"] == 0
    current = read_monitor("MTA-001", include_time_metadata=True)
    assert current["inventory"][0]["quantity"] == 4
    assert len(current["sales"]) == 1
    assert current["summary"]["revenue"] == 150


def test_ct07_totals_beyond_history_limit(timed_db):
    events.process_event(_event("LOAD", "LOAD1", 20))
    for index in range(12):
        events.process_event(_sale(f"E{index}", f"S{index}"))
    result = read_monitor("MTA-001", include_time_metadata=True)
    assert result["inventory"][0]["quantity"] == 13
    assert len(result["sales"]) == 10
    assert result["summary"]["sale_count"] == 12
    assert result["summary"]["revenue"] == 1800


@pytest.fixture
def fail_commercial_commit(monkeypatch):
    original = events.get_db_connection

    @contextmanager
    def fail():
        with original() as conn:
            def authorize(action, arg1, arg2, database, trigger):
                if action == sqlite3.SQLITE_TRANSACTION and arg1 == "COMMIT":
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            conn.set_authorizer(authorize)
            yield conn

    monkeypatch.setattr(events, "get_db_connection", fail)
    return original


def _assert_failed_commit(timed_db):
    with pytest.raises(HTTPException) as exc:
        events.process_event(_event())
    assert exc.value.status_code == 503
    assert timed_db.execute("SELECT COUNT(*) FROM events").fetchone() == (0,)
    assert timed_db.execute("SELECT COUNT(*) FROM sales").fetchone() == (0,)
    assert timed_db.execute("SELECT quantity,updated_at FROM inventory").fetchone() == (5, None)


def test_ct08_commit_failure(timed_db, fail_commercial_commit):
    _assert_failed_commit(timed_db)


def test_ct09_retry_after_failure(timed_db, fail_commercial_commit, monkeypatch):
    _assert_failed_commit(timed_db)
    monkeypatch.setattr(events, "get_db_connection", fail_commercial_commit)
    monkeypatch.setattr(events, "server_received_at", lambda: EARLIER)
    assert events.process_event(_event())["status"] == "accepted"
    assert events.process_event(_event())["status"] == "already_accepted"
    assert timed_db.execute("SELECT COUNT(*) FROM events").fetchone() == (1,)
    assert timed_db.execute("SELECT COUNT(*),SUM(price) FROM sales").fetchone() == (1, 150)
    assert timed_db.execute("SELECT quantity,updated_at FROM inventory").fetchone() == (4, EARLIER)
    assert timed_db.execute("SELECT received_at FROM sales").fetchone() == (EARLIER,)


@pytest.mark.parametrize("occurred", ["invalid", "2026-12-06T08:00:00-05:00"])
def test_ct10_inspection_detects_bad_history(timed_db, tmp_path, occurred):
    events.process_event(_fault_event("ERROR_SET", "F1"))
    events.process_event(_fault_event("ERROR_CLEAR", "F2", timestamp=RECEIPT))
    with timed_db:
        timed_db.execute("UPDATE device_errors SET occurred_at=?", (occurred,))
    with pytest.raises(MigrationError, match="historical fault|Historical fault"):
        inspect(tmp_path / "time.db")
    assert timed_db.execute("SELECT occurred_at FROM device_errors").fetchone() == (occurred,)


def test_e861_monitor_status_opt_in(timed_db):
    with timed_db, closing(timed_db.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        _internal_fault(cur, 100, "ERROR_SET", None)
        _internal_fault(cur, 101, "ERROR_CLEAR", None)
        _internal_fault(cur, 102, "ERROR_SET", None, "COOLING_FAIL")
    legacy = read_monitor("MTA-001")
    extended = read_monitor("MTA-001", include_fault_status=True)
    assert set(legacy) == set(extended)
    assert legacy["inventory"] == extended["inventory"]
    assert legacy["sales"] == extended["sales"]
    assert all("status" not in row for row in legacy["errors"])
    assert {row["error_code"]: row["status"] for row in extended["errors"]} == {
        "COIN_JAM": "CLEARED", "COOLING_FAIL": "ACTIVE",
    }
    assert all(row["cleared_at"] is None for row in extended["errors"])
