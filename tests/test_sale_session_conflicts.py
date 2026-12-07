"""E6 session conflicts preserve commercial history and use the E5 registry."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from conftest import new_id, stock
from virtualmta import VirtualMTA


def test_session_conflict_grouping_and_accounting(stocked, db):
    original, status, _ = stocked.sell("COLA")
    assert status == 200
    before = tuple(db.execute("SELECT * FROM sales WHERE event_id=?", (original["event_id"],)).fetchone())
    other = {**original, "event_id": original["event_id"] + "-retry"}
    for count in (1, 2):
        assert stocked.post("/api/v1/device/events", other) == (409, {"detail": "Sale session conflict"})
        row = db.execute(
            "SELECT conflict_id, conflict_type, original_event_id, session_id, occurrence_count "
            "FROM event_conflicts WHERE event_id=?", (other["event_id"],),
        ).fetchone()
        assert tuple(row)[1:] == ("SESSION_CONFLICT", original["event_id"], original["session_id"], count)
        assert db.execute(
            "SELECT COUNT(*) FROM event_conflict_history WHERE conflict_id=?", (row[0],),
        ).fetchone()[0] == 1
    assert stock(db, stocked.device_id, "COLA") == 4
    assert db.execute("SELECT COUNT(*) FROM events WHERE event_id=?", (other["event_id"],)).fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM sales WHERE device_id=?", (stocked.device_id,)).fetchone()[0] == 1
    assert tuple(db.execute("SELECT * FROM sales WHERE event_id=?", (original["event_id"],)).fetchone()) == before
    assert stocked.post("/api/v1/device/events", original) == (
        200, {"status": "already_accepted", "event_id": original["event_id"]},
    )


def test_same_session_on_different_devices(stocked, db, server_url, device_key):
    original, status, _ = stocked.sell("COLA")
    assert status == 200
    other_id = "MTA-001"
    with db:
        db.execute("INSERT OR IGNORE INTO devices (device_id) VALUES (?)", (other_id,))
        db.execute("INSERT OR IGNORE INTO inventory (device_id,product_id,quantity) VALUES (?, 'COLA', 0)", (other_id,))
    other = VirtualMTA(server_url, other_id, device_key)
    assert other.load("COLA", 1)[1] == 200
    before = stock(db, other_id, "COLA")
    body = {**original, "device_id": other_id, "event_id": original["event_id"] + "-other"}
    assert other.post("/api/v1/device/events", body) == (
        200, {"status": "accepted", "event_id": body["event_id"]},
    )
    assert stock(db, other_id, "COLA") == before - 1
    assert stock(db, stocked.device_id, "COLA") == 4
    assert db.execute(
        "SELECT COUNT(*) FROM sales WHERE session_id=?", (original["session_id"],),
    ).fetchone()[0] == 2
    assert db.execute("SELECT COUNT(*) FROM event_conflicts WHERE event_id=?", (body["event_id"],)).fetchone()[0] == 0


def test_event_id_conflict_precedes_session_conflict(stocked, db):
    original, status, _ = stocked.sell("COLA")
    assert status == 200
    body = {**original, "data": {**original["data"], "price": original["data"]["price"] + 1}}
    assert stocked.post("/api/v1/device/events", body) == (409, {"detail": "Event ID conflict"})
    assert db.execute(
        "SELECT conflict_type FROM event_conflicts WHERE event_id=?", (body["event_id"],),
    ).fetchone()[0] == "EVENT_ID_CONFLICT"
    assert stock(db, stocked.device_id, "COLA") == 4


def test_uncomparable_sale_session_refuses_ack(stocked, db):
    original, status, _ = stocked.sell("COLA")
    assert status == 200
    with db:
        db.execute("UPDATE events SET data=? WHERE event_id=?",
                   ('{"price":150,"price":151}', original["event_id"]))
    body = {**original, "event_id": original["event_id"] + "-new"}
    assert stocked.post("/api/v1/device/events", body) == (503, {"detail": "Event cannot be acknowledged"})
    assert stock(db, stocked.device_id, "COLA") == 4
    assert db.execute("SELECT COUNT(*) FROM events WHERE event_id=?", (body["event_id"],)).fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM event_conflicts WHERE event_id=?", (body["event_id"],)).fetchone()[0] == 0


def _sale_body(device_id, session_id):
    return {
        "device_id": device_id, "event_id": new_id(), "session_id": session_id,
        "event_type": "SALE", "created_at": "2026-12-06T08:00:00Z",
        "data": {"product_id": "COLA", "price": 150, "payment": "SUCCESS", "dispense": "SUCCESS"},
    }


def _parallel_sales(requests):
    barrier = Barrier(2)

    def send(item):
        device, body = item
        barrier.wait(timeout=5)
        return device.post("/api/v1/device/events", body)

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(send, requests))


def _assert_accounting(db, device_id, session_id, count, quantity):
    assert stock(db, device_id, "COLA") == quantity
    assert tuple(db.execute(
        "SELECT COUNT(*), COALESCE(SUM(price),0) FROM sales WHERE device_id=? AND session_id=?",
        (device_id, session_id),
    ).fetchone()) == (count, count * 150)
    assert db.execute(
        "SELECT COUNT(*) FROM events WHERE device_id=? AND session_id=? AND event_type='SALE'",
        (device_id, session_id),
    ).fetchone()[0] == count


def test_concurrent_distinct_events_same_session(stocked, db):
    session = new_id()
    bodies = [_sale_body(stocked.device_id, session) for _ in range(2)]
    results = _parallel_sales([(stocked, body) for body in bodies])
    assert sorted(status for status, _ in results) == [200, 409]
    winner = next(body for body, result in zip(bodies, results, strict=True) if result[0] == 200)
    loser = next(body for body, result in zip(bodies, results, strict=True) if result[0] == 409)
    _assert_accounting(db, stocked.device_id, session, 1, 4)
    row = db.execute(
        "SELECT conflict_id, conflict_type, original_event_id, occurrence_count "
        "FROM event_conflicts WHERE event_id=?", (loser["event_id"],),
    ).fetchone()
    assert tuple(row)[1:] == ("SESSION_CONFLICT", winner["event_id"], 1)
    assert db.execute(
        "SELECT COUNT(*) FROM event_conflict_history WHERE conflict_id=?", (row[0],),
    ).fetchone()[0] == 1


def test_concurrent_identical_sale(stocked, db):
    session = new_id()
    body = _sale_body(stocked.device_id, session)
    results = _parallel_sales([(stocked, body), (stocked, body)])
    assert sorted((status, answer["status"]) for status, answer in results) == [
        (200, "accepted"), (200, "already_accepted"),
    ]
    _assert_accounting(db, stocked.device_id, session, 1, 4)
    assert db.execute("SELECT COUNT(*) FROM event_conflicts WHERE event_id=?", (body["event_id"],)).fetchone()[0] == 0


def test_concurrent_sales_different_devices(stocked, db, server_url, device_key):
    other_id = "MTA-001"
    with db:
        db.execute("INSERT OR IGNORE INTO devices (device_id) VALUES (?)", (other_id,))
        db.execute("INSERT OR IGNORE INTO inventory (device_id,product_id,quantity) VALUES (?, 'COLA', 0)", (other_id,))
    other = VirtualMTA(server_url, other_id, device_key)
    assert other.load("COLA", 1)[1] == 200
    before = stock(db, other_id, "COLA")
    session = new_id()
    bodies = [_sale_body(device.device_id, session) for device in (stocked, other)]
    results = _parallel_sales(list(zip((stocked, other), bodies, strict=True)))
    assert [(status, answer["status"]) for status, answer in results] == [
        (200, "accepted"), (200, "accepted"),
    ]
    _assert_accounting(db, stocked.device_id, session, 1, 4)
    _assert_accounting(db, other_id, session, 1, before - 1)
    assert db.execute("SELECT COUNT(*) FROM event_conflicts WHERE session_id=?", (session,)).fetchone()[0] == 0


@pytest.mark.parametrize("failure", ["registry", "history", "commit"])
def test_session_conflict_failure_and_retry(stocked, db, failure):
    session = new_id()
    original = _sale_body(stocked.device_id, session)
    other = _sale_body(stocked.device_id, session)
    assert stocked.post("/api/v1/device/events", original)[0] == 200
    table = "event_conflict_history" if failure == "history" else "event_conflicts"
    with db:
        if failure == "commit":
            db.execute("CREATE TABLE e6_test_parent (id INTEGER PRIMARY KEY)")
            db.execute(
                "CREATE TABLE e6_test_child (id INTEGER REFERENCES e6_test_parent(id) "
                "DEFERRABLE INITIALLY DEFERRED)"
            )
            action = "INSERT INTO e6_test_child VALUES (1);"
        else:
            action = "SELECT RAISE(ABORT, 'simulated session conflict failure');"
        db.execute(f"CREATE TRIGGER e6_test_failure AFTER INSERT ON {table} BEGIN {action} END")
    try:
        assert stocked.post("/api/v1/device/events", other) == (503, {"detail": "Event cannot be acknowledged"})
        _assert_accounting(db, stocked.device_id, session, 1, 4)
        assert db.execute("SELECT COUNT(*) FROM event_conflicts WHERE session_id=?", (session,)).fetchone()[0] == 0
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        if failure == "commit":
            assert db.execute("SELECT COUNT(*) FROM e6_test_child").fetchone()[0] == 0
    finally:
        with db:
            db.execute("DROP TRIGGER e6_test_failure")
            if failure == "commit":
                db.execute("DROP TABLE e6_test_child")
                db.execute("DROP TABLE e6_test_parent")
    assert stocked.post("/api/v1/device/events", other) == (409, {"detail": "Sale session conflict"})
    _assert_accounting(db, stocked.device_id, session, 1, 4)
    row = db.execute(
        "SELECT conflict_id, original_event_id, occurrence_count FROM event_conflicts WHERE event_id=?",
        (other["event_id"],),
    ).fetchone()
    assert tuple(row)[1:] == (original["event_id"], 1)
    assert db.execute(
        "SELECT COUNT(*) FROM event_conflict_history WHERE conflict_id=?", (row[0],),
    ).fetchone()[0] == 1


@pytest.mark.parametrize(("field", "value"), [
    ("price", 250),
    ("product_id", "WATER"),
    ("payment", "FAILED"),
    ("dispense", "FAILED"),
    ("sold_at", "2026-12-06T09:00:00Z"),
])
def test_inconsistent_sale_session_refuses_ack(stocked, db, field, value):
    original = _sale_body(stocked.device_id, new_id())
    assert stocked.post("/api/v1/device/events", original)[0] == 200
    with db:
        db.execute(f"UPDATE sales SET {field}=? WHERE event_id=?", (value, original["event_id"]))
    before = tuple(db.execute("SELECT * FROM sales WHERE event_id=?", (original["event_id"],)).fetchone())
    other = {**original, "event_id": new_id()}
    assert stocked.post("/api/v1/device/events", other) == (503, {"detail": "Event cannot be acknowledged"})
    assert tuple(db.execute("SELECT * FROM sales WHERE event_id=?", (original["event_id"],)).fetchone()) == before
    assert stock(db, stocked.device_id, "COLA") == 4
    assert db.execute("SELECT COUNT(*) FROM events WHERE event_id=?", (other["event_id"],)).fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM event_conflicts WHERE session_id=?", (original["session_id"],)).fetchone()[0] == 0


def test_identical_sale_missing_projection(stocked, db):
    original = _sale_body(stocked.device_id, new_id())
    assert stocked.post("/api/v1/device/events", original)[0] == 200
    with db:
        db.execute("DELETE FROM sales WHERE event_id=?", (original["event_id"],))
    for body in (original, {**original, "event_id": new_id()}):
        assert stocked.post("/api/v1/device/events", body) == (503, {"detail": "Event cannot be acknowledged"})
    assert stock(db, stocked.device_id, "COLA") == 4
    assert db.execute("SELECT COUNT(*) FROM sales WHERE device_id=?", (stocked.device_id,)).fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM events WHERE session_id=?", (original["session_id"],)).fetchone()[0] == 1
    assert db.execute("SELECT COUNT(*) FROM event_conflicts WHERE session_id=?", (original["session_id"],)).fetchone()[0] == 0


def test_identical_sale_inconsistent_projection(stocked, db):
    original = _sale_body(stocked.device_id, new_id())
    assert stocked.post("/api/v1/device/events", original)[0] == 200
    with db:
        db.execute("UPDATE sales SET price=250 WHERE event_id=?", (original["event_id"],))
    assert stocked.post("/api/v1/device/events", original) == (503, {"detail": "Event cannot be acknowledged"})
    assert stock(db, stocked.device_id, "COLA") == 4
    assert db.execute("SELECT price FROM sales WHERE event_id=?", (original["event_id"],)).fetchone()[0] == 250
    assert db.execute("SELECT COUNT(*) FROM event_conflicts WHERE session_id=?", (original["session_id"],)).fetchone()[0] == 0


def test_consistent_legacy_sale_timezone(stocked, db):
    original = _sale_body(stocked.device_id, new_id())
    assert stocked.post("/api/v1/device/events", original)[0] == 200
    with db:
        db.execute("UPDATE sales SET sold_at='2026-12-06T11:00:00+03:00' WHERE event_id=?",
                   (original["event_id"],))
    assert stocked.post("/api/v1/device/events", original) == (
        200, {"status": "already_accepted", "event_id": original["event_id"]},
    )
    other = {**original, "event_id": new_id()}
    assert stocked.post("/api/v1/device/events", other) == (409, {"detail": "Sale session conflict"})
    _assert_accounting(db, stocked.device_id, original["session_id"], 1, 4)
    assert db.execute("SELECT sold_at FROM sales WHERE event_id=?", (original["event_id"],)).fetchone()[0] == "2026-12-06T11:00:00+03:00"
