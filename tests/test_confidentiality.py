"""Confidentiality regressions for incoming operational API requests."""

import json

import pytest


@pytest.mark.parametrize("route", ["events", "heartbeat"])
def test_extra_envelope_refused(mta, db, route):
    body = {"device_id": mta.device_id, "private_extension": "SYNTHETIC_SECRET"}
    if route == "events":
        body.update(event_id="SAFE-E1", event_type="LOAD",
                    created_at="2026-01-01T00:00:00Z",
                    data={"product_id": "COLA", "quantity": 1})
    else:
        body.update(state="IDLE", active_error="NONE")
    status, answer = mta.post("/api/v1/device/" + route, body)
    assert status == 400
    assert "SYNTHETIC_SECRET" not in json.dumps(answer)
    assert db.execute("SELECT COUNT(*) FROM events WHERE device_id=?", (mta.device_id,)).fetchone()[0] == 0


@pytest.mark.parametrize(("field", "value"), [
    ("state", "SYNTHETIC_SECRET"),
    ("active_error", "SYNTHETIC_SECRET"),
])
def test_heartbeat_invalid_values_refused(mta, db, field, value):
    body = {"device_id": mta.device_id, "state": "ERROR", "active_error": "NONE"}
    before = tuple(db.execute("SELECT * FROM devices WHERE device_id=?", (mta.device_id,)).fetchone())
    body[field] = value
    status, answer = mta.post("/api/v1/device/heartbeat", body)
    assert status == 400
    assert value not in json.dumps(answer)
    assert tuple(db.execute("SELECT * FROM devices WHERE device_id=?", (mta.device_id,)).fetchone()) == before


def test_model_error_does_not_echo_input(mta):
    status, answer = mta.post("/api/v1/device/events", {
        "device_id": mta.device_id, "event_id": "SAFE-E1",
        "event_type": "LOAD", "created_at": "SYNTHETIC_SECRET",
    })
    assert status == 422
    assert "SYNTHETIC_SECRET" not in json.dumps(answer)


def test_invalid_event_id_not_echoed(mta):
    _, status, answer = mta.event("LOAD", {"product_id": "COLA", "quantity": 1},
                                  event_id="SYNTHETIC SECRET")
    assert status == 400
    assert "SYNTHETIC" not in json.dumps(answer)


def test_conflict_unknown_product_and_session_redacted(mta, db):
    body, status, _ = mta.load("COLA", 3)
    assert status == 200
    other = {**body, "session_id": "SYNTHETIC SECRET",
             "data": {"product_id": "SYNTHETIC_SECRET", "quantity": 4}}
    for _ in range(2):
        assert mta.post("/api/v1/device/events", other)[0] == 409
    rows = db.execute(
        "SELECT incoming_payload, session_id, occurrence_count FROM event_conflicts WHERE event_id=?",
        (body["event_id"],),
    ).fetchall()
    assert len(rows) == 2
    for row in rows:
        assert "SYNTHETIC" not in row[0]
        assert json.loads(row[0])["redacted"] is True
        assert row[1] is None
        assert row[2] == 1
