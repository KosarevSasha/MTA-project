"""E6 session conflicts preserve commercial history and use the E5 registry."""

from conftest import stock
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
        db.execute("INSERT OR IGNORE INTO inventory VALUES (?, 'COLA', 0)", (other_id,))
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
