"""DS-03 real SQLite and ASGI read-only contract tests."""
import asyncio
import json
import sqlite3
from dataclasses import replace

import pytest
from fastapi import FastAPI

from mta_project.api.diagnostic import configure_diagnostics, router
from mta_project.auth import COOKIE_NAME, _sign_session
from mta_project.services.diagnostic_reader import DiagnosticReader
from mta_project.storage.diagnostic import (
    DiagnosticBatch,
    DiagnosticEvent,
    DiagnosticSnapshot,
)

BOOT = "a728ce10-4f20-4b13-9810-54fda162dc89"
BOOT2 = "a728ce10-4f20-4b13-9810-54fda162dc90"
DEVICE = "MTA-001"
BASE = "/api/v1/diagnostics/" + DEVICE
SECRET = "s" * 48


@pytest.fixture
def bench(tmp_path, monkeypatch):
    op = tmp_path / "mta.db"
    with sqlite3.connect(op) as conn:
        conn.execute("CREATE TABLE inventory(quantity INTEGER)")
        conn.execute("INSERT INTO inventory VALUES (7)")
    monkeypatch.setenv("MTA_DB_PATH", str(op))
    monkeypatch.setenv("MTA_DIAG_DB_PATH", str(tmp_path / "mta_diag.db"))
    monkeypatch.setenv("MTA_DIAG_ENVIRONMENT", "TEST")
    monkeypatch.setenv("MTA_ADMIN_PASSWORD_HASH", "pbkdf2_sha256$200000$00$00")
    monkeypatch.setenv("MTA_SESSION_SECRET", SECRET)
    app = FastAPI()
    app.include_router(router)
    configure_diagnostics(app)
    store = app.state.diagnostic_store
    events = tuple(DiagnosticEvent(n, n * 10, None, "PAYMENT" if n == 3 else "STATE",
                                   "WARN" if n == 3 else "INFO", "CHANGED", {})
                   for n in (1, 3, 5))
    batch = DiagnosticBatch(DEVICE, BOOT, "0.4.14-DIAG", None, 2,
                            DiagnosticSnapshot(100, {"state": "IDLE"}), events)
    store.persist(batch)
    return app, store, op, batch


def get(app, path, *, query="", authenticated=True, device_key=False):
    messages = []
    headers = []
    if authenticated:
        cookie = COOKIE_NAME + "=" + _sign_session(SECRET.encode())
        headers.append((b"cookie", cookie.encode()))
    if device_key:
        headers.append((b"x-mta-key", b"k" * 40))
    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}
    async def send(message):
        messages.append(message)
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "GET", "scheme": "http", "path": path, "raw_path": path.encode(),
        "query_string": query.encode(), "root_path": "", "headers": headers,
        "client": ("127.0.0.1", 12345), "server": ("127.0.0.1", 80),
    }
    asyncio.run(app(scope, receive, send))
    start = next(m for m in messages if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return start["status"], json.loads(body), dict(start["headers"])


@pytest.mark.parametrize("suffix", ["/boots", "/snapshot", f"/boots/{BOOT}/events", f"/boots/{BOOT}/export"])
def test_operator_required(bench, suffix):
    assert get(bench[0], BASE + suffix, authenticated=False, device_key=True)[0] == 401


def test_snapshot_and_coverage(bench):
    status, data, headers = get(bench[0], BASE + "/snapshot")
    assert status == 200 and headers[b"cache-control"] == b"no-store"
    assert data["boot"]["boot_id"] == BOOT
    assert data["snapshot"]["data"] == {"state": "IDLE"}
    assert data["coverage"] == {"stored_count": 3, "first_sequence": 1,
                                "last_sequence": 5, "missing_through_last": 2}
    assert data["active_boot_confirmed"] is False
    assert data["snapshot"]["receipt_freshness"] == "recent"


def test_late_old_boot_does_not_replace_first_observed(bench):
    app, store, _, batch = bench
    store.persist(replace(batch, boot_id=BOOT2))
    store.persist(batch)
    assert get(app, BASE + "/snapshot")[1]["boot"]["boot_id"] == BOOT2
    assert get(app, BASE + "/snapshot", query="boot_id=" + BOOT)[1]["boot"]["boot_id"] == BOOT


def test_boot_pagination(bench):
    app, store, _, batch = bench
    store.persist(replace(batch, boot_id=BOOT2))
    _, result, _ = get(app, BASE + "/boots", query="limit=1")
    assert result["boots"][0]["boot_id"] == BOOT2 and result["next_offset"] == 1
    _, result, _ = get(app, BASE + "/boots", query="limit=1&offset=1")
    assert result["boots"][0]["boot_id"] == BOOT and result["next_offset"] is None


def test_event_pagination_and_high_water(bench):
    app, store, _, batch = bench
    path = BASE + f"/boots/{BOOT}/events"
    _, page, _ = get(app, path, query="limit=2")
    assert [e["diag_seq"] for e in page["events"]] == [1, 3]
    assert page["has_more"] and page["next_after_seq"] == 3 and page["through_seq"] == 5
    store.persist(replace(batch, events=(replace(batch.events[0], diag_seq=6),)))
    _, page, _ = get(app, path, query="after_seq=3&through_seq=5")
    assert [e["diag_seq"] for e in page["events"]] == [5]
    assert not page["has_more"]


def test_filter_does_not_change_coverage(bench):
    _, page, _ = get(bench[0], BASE + f"/boots/{BOOT}/events", query="source=PAYMENT&level=WARN")
    assert [e["diag_seq"] for e in page["events"]] == [3]
    assert page["coverage"]["missing_through_last"] == 2


def test_gap_can_close(bench):
    _, store, _, batch = bench
    store.persist(replace(batch, events=(replace(batch.events[0], diag_seq=2),)))
    data = DiagnosticReader(store).snapshot(DEVICE)
    assert data["coverage"]["missing_through_last"] == 1
    assert data["boot"]["dropped_events"] == 2


def test_export_read_only_and_partial_marker(bench):
    app, store, op, _ = bench
    before = (op.read_bytes(), store.path.read_bytes())
    status, data, headers = get(app, BASE + f"/boots/{BOOT}/export", query="limit=1")
    assert status == 200 and data["export_version"] == 1 and data["has_more"]
    assert data["events"][0]["occurred_at"] is None
    assert headers[b"content-disposition"].startswith(b"attachment;")
    assert before == (op.read_bytes(), store.path.read_bytes())


def test_read_connection_forbids_write(bench):
    with bench[1].read_connection() as conn, pytest.raises(sqlite3.OperationalError):
        conn.execute("DELETE FROM diag_events")


def test_unknown_boot_and_device(bench):
    app = bench[0]
    assert get(app, BASE + f"/boots/{BOOT2}/events")[0] == 404
    assert get(app, "/api/v1/diagnostics/MTA-002/snapshot")[0] == 404
    assert get(app, "/api/v1/diagnostics/MTA-002/boots")[1]["boots"] == []


@pytest.mark.parametrize("query,status", [("limit=501", 422), ("after_seq=-1", 422),
                                           ("source=BAD", 400), ("level=BAD", 400),
                                           ("after_seq=5&through_seq=2", 400)])
def test_bad_filters(bench, query, status):
    assert get(bench[0], BASE + f"/boots/{BOOT}/events", query=query)[0] == status


def test_missing_snapshot(bench):
    app, store, _, batch = bench
    store.persist(replace(batch, boot_id=BOOT2, snapshot=None))
    assert get(app, BASE + "/snapshot")[1]["snapshot"] is None


def test_unavailable_store(bench):
    app, store, _, _ = bench
    store.path.unlink()
    assert get(app, BASE + "/snapshot")[0] == 503


def test_stale_snapshot(bench):
    app, store, _, _ = bench
    with sqlite3.connect(store.path) as conn:
        conn.execute("UPDATE diag_snapshots SET received_at='2000-01-01T00:00:00Z'")
    assert get(app, BASE + "/snapshot")[1]["snapshot"]["receipt_freshness"] == "stale"
