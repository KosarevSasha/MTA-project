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
    assert status == 503
    assert "status" not in answer
    assert stock(db, mta.device_id, "COLA") == 3
    assert tuple(db.execute("SELECT * FROM events WHERE event_id=?", (body["event_id"],)).fetchone()) == before
    assert send(mta, body)[1]["status"] == "already_accepted"


def test_identical_reordered_payload(mta, db):
    body, status, _ = mta.event("LOAD", {"product_id": "COLA", "quantity": 3,
                                           "extra": {"x": 1, "y": True}})
    assert status == 200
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
    assert status == 503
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
    assert sorted(status for status, _ in results) == [200, 503]
    winner = next(item for item, result in zip(requests, results, strict=True) if result[0] == 200)
    assert stock(db, mta.device_id, "COLA") == winner["data"]["quantity"]
    assert db.execute("SELECT COUNT(*) FROM events WHERE event_id=?", (body["event_id"],)).fetchone()[0] == 1


def test_cross_device_event_id_conflict(mta, db, server_url, device_key):
    from virtualmta import VirtualMTA

    body, status, _ = mta.load("COLA", 3)
    assert status == 200
    other_id = "MTA-001"
    with db:
        db.execute("INSERT OR IGNORE INTO devices (device_id) VALUES (?)", (other_id,))
        db.execute("INSERT OR IGNORE INTO inventory VALUES (?, 'COLA', 0)", (other_id,))
    other = VirtualMTA(server_url, other_id, device_key)
    before = stock(db, other_id, "COLA")
    status, answer = send(other, {**body, "device_id": other_id})
    assert status == 503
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
