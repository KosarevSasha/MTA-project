"""New-event identifier and dictionary policy on the disposable HTTP server."""

import pytest
from conftest import stock

from mta_project.validation import configured_fault_codes, valid_identifier


@pytest.mark.parametrize(("value", "limit", "valid"), [
    ("MTA-001-E0000000001", 64, True),
    ("a" * 64, 64, True),
    ("a" * 65, 64, False),
    ("a" * 32, 32, True),
    ("a" * 33, 32, False),
    ("", 64, False),
    ("a b", 64, False),
    ("a\n", 64, False),
    ("a@b", 64, False),
    ("é", 64, False),
    (None, 64, False),
])
def test_identifier_format(value, limit, valid):
    assert valid_identifier(value, limit) is valid


@pytest.mark.parametrize(("field", "value"), [
    ("event_id", "x" * 65),
    ("event_id", "bad id"),
    ("session_id", "x" * 65),
    ("session_id", "bad id"),
    ("product_id", "bad product"),
    ("product_id", "UNKNOWN_PRODUCT"),
])
def test_new_invalid_identifier_refused(mta, db, field, value):
    body = {
        "event_id": "NEW-" + mta.device_id,
        "device_id": mta.device_id,
        "event_type": "LOAD",
        "session_id": None,
        "created_at": "2026-01-01T00:00:00Z",
        "data": {"product_id": "COLA", "quantity": 3},
    }
    if field == "product_id":
        body["data"][field] = value
    else:
        body[field] = value
    status, _ = mta.post("/api/v1/device/events", body)
    assert status == 400
    assert stock(db, mta.device_id, "COLA") == 0
    assert db.execute("SELECT COUNT(*) FROM events WHERE device_id=?", (mta.device_id,)).fetchone()[0] == 0


def test_unknown_fault_refused(mta, db):
    assert mta.set_error("UNKNOWN_FAULT")[1] == 400
    assert db.execute("SELECT COUNT(*) FROM events WHERE device_id=?", (mta.device_id,)).fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM device_errors WHERE device_id=?", (mta.device_id,)).fetchone()[0] == 0


def test_fault_dictionary_configurable(monkeypatch):
    monkeypatch.setenv("MTA_FAULT_CODES", "NEW_FAULT, OTHER_FAULT")
    assert configured_fault_codes() == {"NEW_FAULT", "OTHER_FAULT"}


def test_legacy_identifier_retry(mta, db):
    body, status, _ = mta.load("COLA", 3)
    assert status == 200
    legacy = "legacy id with spaces"
    with db:
        db.execute("UPDATE events SET event_id=? WHERE event_id=?", (legacy, body["event_id"]))
    body["event_id"] = legacy
    assert mta.post("/api/v1/device/events", body)[1]["status"] == "already_accepted"
    assert stock(db, mta.device_id, "COLA") == 3


def test_retired_fault_can_be_cleared(mta, db):
    body, status, _ = mta.set_error("COIN_JAM")
    assert status == 200
    with db:
        db.execute("UPDATE device_errors SET error_code='RETIRED_FAULT' WHERE set_event_id=?", (body["event_id"],))
    assert mta.clear_error("RETIRED_FAULT")[1] == 200
    assert mta.set_error("RETIRED_FAULT")[1] == 400
    assert db.execute("SELECT cleared_at FROM device_errors WHERE set_event_id=?", (body["event_id"],)).fetchone()[0] is not None
