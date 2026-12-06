"""Final E5 audit boundary and confidentiality regressions."""

import json
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager

import pytest
from conftest import stock
from fastapi import HTTPException

from mta_project.auth import require_device_key
from mta_project.services import monitor
from mta_project.validation import SQLITE_INTEGER_MAX


@pytest.mark.parametrize("kind", ["LOAD", "UNLOAD", "SALE"])
def test_integer_range_refused(mta, db, kind):
    data = {"product_id": "COLA"}
    if kind == "SALE":
        data.update(price=SQLITE_INTEGER_MAX + 1, payment="SUCCESS", dispense="SUCCESS")
    else:
        data["quantity"] = SQLITE_INTEGER_MAX + 1
    body, status, _ = mta.event(kind, data, session_id="audit-session")
    assert status == 400
    assert stock(db, mta.device_id, "COLA") == 0
    assert db.execute("SELECT COUNT(*) FROM events WHERE event_id=?", (body["event_id"],)).fetchone()[0] == 0


def test_inventory_integer_headroom(mta, db):
    assert mta.load("COLA", SQLITE_INTEGER_MAX)[1] == 200
    body, status, _ = mta.load("COLA", 1)
    assert status == 400
    row = db.execute(
        "SELECT quantity, typeof(quantity) FROM inventory WHERE device_id=? AND product_id='COLA'",
        (mta.device_id,),
    ).fetchone()
    assert tuple(row) == (SQLITE_INTEGER_MAX, "integer")
    assert db.execute("SELECT COUNT(*) FROM events WHERE event_id=?", (body["event_id"],)).fetchone()[0] == 0
    assert mta.unload("COLA", SQLITE_INTEGER_MAX)[1] == 200
    assert stock(db, mta.device_id, "COLA") == 0


@pytest.mark.parametrize(("expected", "supplied"), [("k" * 40, "é" * 40), ("é" * 40, "k" * 40)])
def test_non_ascii_device_key_refused(monkeypatch, expected, supplied):
    monkeypatch.setenv("MTA_DEVICE_KEYS", json.dumps({"MTA-001": expected}))
    with pytest.raises(HTTPException) as exc:
        require_device_key("MTA-001", supplied)
    assert exc.value.status_code == 401


def test_non_ascii_operator_username_refused(server_url):
    data = urllib.parse.urlencode({"username": "админ", "password": "synthetic"}).encode()
    request = urllib.request.Request(server_url + "/login", data=data, headers={"Origin": server_url})
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(request).close()
    assert exc.value.code == 401


@pytest.mark.parametrize("operation", [monitor.read_device, monitor.read_monitor])
def test_monitor_database_error_is_safe(monkeypatch, caplog, operation):
    @contextmanager
    def unavailable():
        raise sqlite3.OperationalError("SYNTHETIC_SECRET")
        yield

    monkeypatch.setattr(monitor, "get_db_connection", unavailable)
    with pytest.raises(HTTPException) as exc:
        operation("MTA-001")
    assert exc.value.status_code == 503
    assert "SYNTHETIC_SECRET" not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


def test_missing_device_does_not_echo_input(mta, db_path, monkeypatch):
    monkeypatch.setenv("MTA_DB_PATH", str(db_path))
    result = monitor.read_device("SYNTHETIC SECRET")
    assert result == {"status": "not_found", "device_id": None}
