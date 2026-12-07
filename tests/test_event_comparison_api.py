import json
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import stock


def send(mta, body):
    return mta.post("/api/v1/device/events", body)


@pytest.mark.parametrize("change", ["quantity", "session", "time", "type", "extra"])
def test_conflicting_load_is_not_acknowledged(mta, db, change):
    body, status, _ = mta.load("COLA", 3)
    assert status == 200
    before = tuple(db.execute("SELECT * FROM events WHERE event_id=?", (body["event_id"],)).fetchone())
    other = {**body, "data": dict(body["data"])}
    if change == "quantity":
        other["data"]["quantity"] = 4
    elif change == "session":
        other["session_id"] = "different"
    elif change == "time":
        other["created_at"] = "2026-01-01T00:00:00Z"
    elif change == "type":
        other["event_type"] = "UNLOAD"
    else:
        other["data"]["extra"] = True
    status, answer = send(mta, other)
    assert status == 409
    assert answer == {"detail": "Event ID conflict"}
    assert stock(db, mta.device_id, "COLA") == 3
    assert tuple(db.execute("SELECT * FROM events WHERE event_id=?", (body["event_id"],)).fetchone()) == before
    assert send(mta, body)[1]["status"] == "already_accepted"


def test_identical_reordered_payload(mta, db):
    body, status, _ = mta.load("COLA", 3)
    assert status == 200
    # Simulate a row accepted before strict field validation was introduced.
    body["data"]["extra"] = {"x": 1, "y": True}
    with db:
        db.execute("UPDATE events SET data=? WHERE event_id=?",
                   (json.dumps(body["data"]), body["event_id"]))
    other = {**body, "data": {"extra": {"y": True, "x": 1},
                              "quantity": 3, "product_id": "COLA"}}
    assert send(mta, other) == (200, {"status": "already_accepted", "event_id": body["event_id"]})
    assert stock(db, mta.device_id, "COLA") == 3


@pytest.mark.parametrize("extra", ['"x":1,"x":2', '"x":NaN', '"x":1e999',
                                   '"x":0.10000000000000001'])
def test_ambiguous_raw_json_refused(mta, db, server_url, device_key, extra):
    raw = ('{"event_id":"RAW-' + mta.device_id + '","device_id":' + json.dumps(mta.device_id)
           + ',"event_type":"LOAD","created_at":"2026-01-01T00:00:00Z",'
           + '"data":{"product_id":"COLA","quantity":3,' + extra + '}}')
    request = urllib.request.Request(
        server_url + "/api/v1/device/events", data=raw.encode(),
        headers={"Content-Type": "application/json", "X-MTA-Key": device_key},
    )
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(request, timeout=5)
    assert exc.value.code == 400
    assert stock(db, mta.device_id, "COLA") == 0


def test_concurrent_identical_load(mta, db):
    body = {"event_id": "CONCURRENT-" + mta.device_id, "device_id": mta.device_id,
            "event_type": "LOAD", "created_at": "2026-01-01T00:00:00Z",
            "data": {"product_id": "COLA", "quantity": 3}}
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: send(mta, body), range(2)))
    assert sorted((status, answer["status"]) for status, answer in results) == [
        (200, "accepted"), (200, "already_accepted"),
    ]
    assert stock(db, mta.device_id, "COLA") == 3


def test_submicrosecond_timestamp_refused(mta, db):
    _, status, _ = mta.event("LOAD", {"product_id": "COLA", "quantity": 3},
                             created_at="2026-01-01T00:00:00.0000001Z")
    assert status == 400
    assert stock(db, mta.device_id, "COLA") == 0


def test_conflicting_sale_preserves_revenue_and_stock(stocked, db):
    body, status, _ = stocked.sell("COLA")
    assert status == 200
    before = tuple(db.execute("SELECT * FROM sales WHERE event_id=?", (body["event_id"],)).fetchone())
    other = {**body, "data": {**body["data"], "price": body["data"]["price"] + 1}}
    status, answer = send(stocked, other)
    assert status == 409
    assert "status" not in answer
    assert stock(db, stocked.device_id, "COLA") == 4
    assert tuple(db.execute("SELECT * FROM sales WHERE event_id=?", (body["event_id"],)).fetchone()) == before
    assert send(stocked, body)[1]["status"] == "already_accepted"


def test_concurrent_conflicting_load(mta, db):
    body = {"event_id": "RACE-" + mta.device_id, "device_id": mta.device_id,
            "event_type": "LOAD", "created_at": "2026-01-01T00:00:00Z"}
    requests = [{**body, "data": {"product_id": "COLA", "quantity": qty}}
                for qty in (3, 5)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda item: send(mta, item), requests))
    assert sorted(status for status, _ in results) == [200, 409]
    winner_quantity = next(qty for qty, result in zip((3, 5), results, strict=True) if result[0] == 200)
    assert stock(db, mta.device_id, "COLA") == winner_quantity
    assert db.execute("SELECT COUNT(*) FROM events WHERE event_id=?", (body["event_id"],)).fetchone()[0] == 1


def test_cross_device_event_id_conflict(mta, db, server_url, device_key):
    from virtualmta import VirtualMTA

    body, status, _ = mta.load("COLA", 3)
    assert status == 200
    other_id = "MTA-001"
    with db:
        db.execute("INSERT OR IGNORE INTO devices (device_id) VALUES (?)", (other_id,))
        db.execute("INSERT OR IGNORE INTO inventory (device_id,product_id,quantity) VALUES (?, 'COLA', 0)", (other_id,))
    other = VirtualMTA(server_url, other_id, device_key)
    before = stock(db, other_id, "COLA")
    status, answer = send(other, {**body, "device_id": other_id})
    assert status == 409
    assert "status" not in answer
    assert stock(db, other_id, "COLA") == before
    assert stock(db, mta.device_id, "COLA") == 3


def test_uncomparable_stored_event_refuses_ack(mta, db):
    body, status, _ = mta.load("COLA", 3)
    assert status == 200
    # Deliberately corrupt a disposable historical test row.
    with db:
        db.execute("UPDATE events SET data=? WHERE event_id=?",
                   ('{"product_id":"COLA","quantity":3,"quantity":3}', body["event_id"]))
    status, answer = send(mta, body)
    assert status == 503
    assert "status" not in answer
    assert stock(db, mta.device_id, "COLA") == 3


def test_http_conflict_grouped_after_commit(mta, db):
    body, status, _ = mta.load("COLA", 3)
    assert status == 200
    other = {**body, "data": {**body["data"], "quantity": 4}}
    for count in (1, 2):
        assert send(mta, other) == (409, {"detail": "Event ID conflict"})
        row = db.execute(
            "SELECT conflict_id, occurrence_count, status FROM event_conflicts WHERE event_id=?",
            (body["event_id"],),
        ).fetchone()
        assert tuple(row)[1:] == (count, "OPEN")
        assert db.execute(
            "SELECT COUNT(*) FROM event_conflict_history WHERE conflict_id=?", (row[0],),
        ).fetchone()[0] == 1
    assert stock(db, mta.device_id, "COLA") == 3


@pytest.mark.parametrize("failure", ["registry", "history", "commit"])
def test_http_conflict_failure_and_retry(mta, db, failure):
    body, status, _ = mta.load("COLA", 3)
    assert status == 200
    other = {**body, "data": {**body["data"], "quantity": 4}}
    table = "event_conflict_history" if failure == "history" else "event_conflicts"
    with db:
        if failure == "commit":
            db.execute("CREATE TABLE e5_test_parent (id INTEGER PRIMARY KEY)")
            db.execute(
                "CREATE TABLE e5_test_child (id INTEGER REFERENCES e5_test_parent(id) "
                "DEFERRABLE INITIALLY DEFERRED)"
            )
            action = "INSERT INTO e5_test_child VALUES (1);"
        else:
            action = "SELECT RAISE(ABORT, 'simulated conflict write failure');"
        db.execute(f"CREATE TRIGGER e5_test_failure AFTER INSERT ON {table} BEGIN {action} END")
    try:
        assert send(mta, other) == (503, {"detail": "Event cannot be acknowledged"})
        assert db.execute(
            "SELECT COUNT(*) FROM event_conflicts WHERE event_id=?", (body["event_id"],),
        ).fetchone()[0] == 0
        assert stock(db, mta.device_id, "COLA") == 3
        if failure == "commit":
            assert db.execute("SELECT COUNT(*) FROM e5_test_child").fetchone()[0] == 0
    finally:
        with db:
            db.execute("DROP TRIGGER e5_test_failure")
            if failure == "commit":
                db.execute("DROP TABLE e5_test_child")
                db.execute("DROP TABLE e5_test_parent")
    assert send(mta, other) == (409, {"detail": "Event ID conflict"})
    assert stock(db, mta.device_id, "COLA") == 3
    assert db.execute(
        "SELECT occurrence_count FROM event_conflicts WHERE event_id=?", (body["event_id"],),
    ).fetchone()[0] == 1


@pytest.mark.parametrize(("kind", "data"), [
    ("LOAD", {"product_id": "COLA", "quantity": 1}),
    ("UNLOAD", {"product_id": "COLA", "quantity": 1}),
    ("SALE", {"product_id": "COLA", "price": 150, "payment": "SUCCESS", "dispense": "SUCCESS"}),
    ("ERROR_SET", {"error_code": "DISPENSE_FAILURE"}),
    ("ERROR_CLEAR", {"error_code": "DISPENSE_FAILURE"}),
])
def test_new_extra_fields_refused(mta, db, kind, data):
    body, status, answer = mta.event(kind, {**data, "private_extension": "SYNTHETIC_SECRET"},
                                     session_id="test-session")
    assert status == 400
    assert answer["detail"]["reason"] == "Unexpected event data fields"
    assert "SYNTHETIC_SECRET" not in json.dumps(answer)
    assert db.execute("SELECT COUNT(*) FROM events WHERE event_id=?", (body["event_id"],)).fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM sales WHERE device_id=?", (mta.device_id,)).fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM device_errors WHERE device_id=?", (mta.device_id,)).fetchone()[0] == 0
    assert stock(db, mta.device_id, "COLA") == 0


def test_historical_extra_conflict_is_not_silently_normalized(mta, db):
    body, status, _ = mta.load("COLA", 3)
    assert status == 200
    body["data"]["extra"] = "legacy-A"
    with db:
        db.execute("UPDATE events SET data=? WHERE event_id=?",
                   (json.dumps(body["data"]), body["event_id"]))
    assert send(mta, body)[1]["status"] == "already_accepted"
    other = {**body, "data": {**body["data"], "extra": "legacy-B"}}
    for _ in range(2):
        assert send(mta, other) == (409, {"detail": "Event ID conflict"})
    rows = db.execute(
        "SELECT original_payload,incoming_payload,occurrence_count FROM event_conflicts WHERE event_id=?",
        (body["event_id"],),
    ).fetchall()
    assert len(rows) == 2
    for row in rows:
        assert json.loads(row[0])["redacted"] is True
        assert json.loads(row[1])["redacted"] is True
        assert "legacy-" not in row[0] + row[1]
        assert row[2] == 1
    assert json.loads(db.execute("SELECT data FROM events WHERE event_id=?",
                                 (body["event_id"],)).fetchone()[0]) == body["data"]
    assert stock(db, mta.device_id, "COLA") == 3
