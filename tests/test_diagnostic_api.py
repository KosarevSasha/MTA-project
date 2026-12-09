"""Real ASGI requests and SQLite storage for the DS-02 ingestion contract."""
import asyncio
import copy
import json
import sqlite3

import pytest
from fastapi import FastAPI

from mta_project.api.diagnostic import configure_diagnostics, router

BOOT = "a728ce10-4f20-4b13-9810-54fda162dc89"
KEY = "k" * 40


@pytest.fixture
def bench(tmp_path, monkeypatch):
    op = tmp_path / "mta.db"
    with sqlite3.connect(op) as conn:
        conn.execute("CREATE TABLE inventory(quantity INTEGER)")
        conn.execute("INSERT INTO inventory VALUES (7)")
    monkeypatch.setenv("MTA_DB_PATH", str(op))
    monkeypatch.setenv("MTA_DIAG_DB_PATH", str(tmp_path / "mta_diag.db"))
    monkeypatch.setenv("MTA_DIAG_ENVIRONMENT", "TEST")
    monkeypatch.setenv("MTA_DEVICE_KEYS", json.dumps({"MTA-001": KEY}))
    app = FastAPI()
    app.include_router(router)
    configure_diagnostics(app)
    return app, op, tmp_path / "mta_diag.db"


def packet():
    return {
        "protocol_version": 1, "device_id": "MTA-001", "boot_id": BOOT,
        "firmware_version": "0.4.14-DIAG", "dropped_events": 0,
        "snapshot": {"uptime_ms": 100, "state": "IDLE", "motor_command": False},
        "events": [{
            "diag_seq": 1, "uptime_ms": 90, "occurred_at": None,
            "source": "PAYMENT", "level": "INFO", "event_code": "ACK_OK",
            "data": {"command": "FINAL_PICTURE"},
        }],
    }


def post(app, document=None, *, raw=None, key=KEY, content_type="application/json",
         encoding="identity"):
    """Drive the real ASGI route without adding httpx to locked dependencies."""
    body = raw if raw is not None else json.dumps(document).encode()
    messages = []
    chunks = [body[:len(body)//2], body[len(body)//2:]]
    async def receive():
        if chunks:
            chunk = chunks.pop(0)
            return {"type": "http.request", "body": chunk, "more_body": bool(chunks)}
        return {"type": "http.disconnect"}
    async def send(message):
        messages.append(message)
    headers = [(b"content-type", content_type.encode()), (b"content-encoding", encoding.encode())]
    if key is not None:
        headers.append((b"x-mta-key", key.encode()))
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "POST", "scheme": "http", "path": "/api/v1/diagnostics",
        "raw_path": b"/api/v1/diagnostics", "query_string": b"", "root_path": "",
        "headers": headers, "client": ("127.0.0.1", 12345), "server": ("127.0.0.1", 80),
    }
    asyncio.run(app(scope, receive, send))
    status = next(m["status"] for m in messages if m["type"] == "http.response.start")
    data = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return status, json.loads(data)


def count(path):
    with sqlite3.connect(path) as conn:
        return conn.execute("SELECT COUNT(*) FROM diag_events").fetchone()[0]


def test_commit_and_replay(bench):
    app, op, diag = bench
    before = op.read_bytes()
    status, ack = post(app, packet())
    assert status == 200
    assert ack == {"status": "accepted", "device_id": "MTA-001", "boot_id": BOOT,
                   "accepted_sequences": [1], "snapshot_status": "stored",
                   "inserted": 1, "duplicates": 0}
    assert count(diag) == 1
    status, ack = post(app, packet())
    assert status == 200 and ack["duplicates"] == 1 and ack["inserted"] == 0
    assert count(diag) == 1 and op.read_bytes() == before


@pytest.mark.parametrize("key", [None, "bad"])
def test_auth(bench, key):
    app, _, diag = bench
    assert post(app, packet(), key=key)[0] == 401
    assert count(diag) == 0


def test_conflicting_repeat(bench):
    app, _, diag = bench
    assert post(app, packet())[0] == 200
    b = packet()
    b["events"][0]["data"]["command"] = "READ_CARD"
    assert post(app, b)[0] == 409
    assert count(diag) == 1


@pytest.mark.parametrize("change", ["unknown_field", "raw_payload", "bad_type", "bad_boot",
                                     "bad_time", "bad_version", "too_many", "empty",
                                     "duplicate_seq", "unknown_code", "bool_sequence"])
def test_invalid_packet(bench, change):
    app, _, diag = bench
    b = packet()
    event = b["events"][0]
    if change == "unknown_field":
        b["secret"] = "not-allowed"
    elif change == "raw_payload":
        event["data"]["raw"] = "not-allowed"
    elif change == "bad_type":
        b["snapshot"]["motor_command"] = 1
    elif change == "bad_boot":
        b["boot_id"] = "wrong"
    elif change == "bad_time":
        event["occurred_at"] = "2026-12-09T12:00:00"
    elif change == "bad_version":
        b["protocol_version"] = 2
    elif change == "too_many":
        b["events"] = [copy.deepcopy(event) for _ in range(17)]
    elif change == "empty":
        b["events"], b["snapshot"] = [], None
    elif change == "duplicate_seq":
        b["events"].append(copy.deepcopy(event))
    elif change == "unknown_code":
        event["event_code"] = "UNKNOWN"
    else:
        event["diag_seq"] = True
    assert post(app, b)[0] == 400
    assert count(diag) == 0


@pytest.mark.parametrize("raw", [b'{"device_id":"MTA-001","device_id":"MTA-002"}', b'{"a":NaN}', b'\xff'])
def test_invalid_wire(bench, raw):
    assert post(bench[0], raw=raw)[0] == 400


def test_size_limit(bench):
    assert post(bench[0], raw=b"x" * 32769)[0] == 413


def test_media_type(bench):
    assert post(bench[0], packet(), content_type="text/plain")[0] == 415
    assert post(bench[0], packet(), encoding="gzip")[0] == 415


def test_disabled_and_bad_path(bench, monkeypatch):
    app, op, _ = bench
    monkeypatch.setenv("MTA_DIAG_ENVIRONMENT", "PROD")
    configure_diagnostics(app)
    assert post(app, packet())[0] == 503
    monkeypatch.setenv("MTA_DIAG_ENVIRONMENT", "TEST")
    monkeypatch.setenv("MTA_DIAG_DB_PATH", str(op))
    before = op.read_bytes()
    configure_diagnostics(app)
    assert post(app, packet())[0] == 503
    assert op.read_bytes() == before


def test_storage_unavailable(bench):
    app, _, diag = bench
    diag.unlink()
    assert post(app, packet())[0] == 503


def test_stale_snapshot(bench):
    app, _, _ = bench
    assert post(app, packet())[0] == 200
    b = packet()
    b["snapshot"]["uptime_ms"] = 99
    status, ack = post(app, b)
    assert status == 200 and ack["snapshot_status"] == "stale"
