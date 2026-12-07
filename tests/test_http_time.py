"""TM42: real HTTP v1 time and accounting checks on disposable schemas 6/8."""

import http.cookiejar
import json
import urllib.parse
import urllib.request

import pytest
from conftest import ADMIN_PASSWORD, new_id

from mta_project.time_utils import normalize_calendar_time

ROUTE = "/api/v1/device/events"
EARLY = "2026-01-01T08:00:00.123456Z"
LATE = "2026-01-02T08:00:00.123456Z"
SALE = {"product_id": "COLA", "price": 150, "payment": "SUCCESS", "dispense": "SUCCESS"}


def _timed(db):
    return any(row[1] == "received_at" for row in db.execute("PRAGMA table_info(events)"))


def _event(db, event_id):
    return db.execute("SELECT * FROM events WHERE event_id=?", (event_id,)).fetchone()


def _inventory(db, mta):
    return db.execute(
        "SELECT * FROM inventory WHERE device_id=? AND product_id='COLA'", (mta.device_id,),
    ).fetchone()


def _sale(db, event_id):
    return db.execute("SELECT * FROM sales WHERE event_id=?", (event_id,)).fetchone()


def _fault(db, mta):
    return db.execute(
        "SELECT * FROM device_errors WHERE device_id=? AND error_code='COIN_JAM'", (mta.device_id,),
    ).fetchone()


def _accepted(mta, kind, data, when=EARLY, session_id=None):
    body, status, answer = mta.event(kind, data, created_at=when, session_id=session_id)
    assert (status, answer) == (200, {"status": "accepted", "event_id": body["event_id"]})
    return body


def _time(db, body, expected):
    row = _event(db, body["event_id"])
    assert row["created_at"] == expected
    if _timed(db):
        assert row["device_time"] == expected
        receipt = row["received_at"]
        assert receipt is not None
        assert normalize_calendar_time(receipt) == receipt
    return row


def test_ht01_load_offset(mta, db):
    body = _accepted(mta, "LOAD", {"product_id": "COLA", "quantity": 3},
                     "2026-01-01T11:00:00.123456+03:00")
    row = _time(db, body, EARLY)
    inv = _inventory(db, mta)
    assert inv["quantity"] == 3
    if _timed(db):
        assert inv["updated_at"] == row["received_at"]


def test_ht02_sale(stocked, db):
    body = _accepted(stocked, "SALE", SALE, session_id=new_id())
    row = _time(db, body, EARLY)
    sale = _sale(db, body["event_id"])
    assert (sale["sold_at"], sale["price"]) == (EARLY, 150)
    assert _inventory(db, stocked)["quantity"] == 4
    if _timed(db):
        assert sale["received_at"] == row["received_at"]
        assert _inventory(db, stocked)["updated_at"] >= row["received_at"]


def test_ht03_sale_retry(stocked, db):
    body = _accepted(stocked, "SALE", SALE, session_id=new_id())
    event_id = body["event_id"]
    before = tuple(_event(db, event_id)), tuple(_sale(db, event_id)), tuple(_inventory(db, stocked))
    assert stocked.post(ROUTE, body) == (200, {"status": "already_accepted", "event_id": event_id})
    assert before == (
        tuple(_event(db, event_id)), tuple(_sale(db, event_id)), tuple(_inventory(db, stocked)),
    )
    assert _inventory(db, stocked)["quantity"] == 4


def test_ht04_unload(stocked, db):
    before = _inventory(db, stocked)
    body = _accepted(stocked, "UNLOAD", {"product_id": "COLA", "quantity": 2})
    row = _time(db, body, EARLY)
    after = _inventory(db, stocked)
    assert after["quantity"] == 3
    if _timed(db):
        assert after["updated_at"] == max(before["updated_at"], row["received_at"])


def test_ht05_conflict(stocked, db):
    body = _accepted(stocked, "SALE", SALE, session_id=new_id())
    event_id = body["event_id"]
    before = tuple(_event(db, event_id)), tuple(_sale(db, event_id)), tuple(_inventory(db, stocked))
    assert stocked.post(ROUTE, {**body, "data": {**SALE, "price": 151}})[0] == 409
    assert before == (
        tuple(_event(db, event_id)), tuple(_sale(db, event_id)), tuple(_inventory(db, stocked)),
    )
    assert db.execute(
        "SELECT COUNT(*) FROM event_conflicts WHERE event_id=?", (event_id,),
    ).fetchone()[0] == 1


def test_ht06_rejected_sale(mta, db):
    before = tuple(_inventory(db, mta))
    body, status, _ = mta.event("SALE", SALE, session_id=new_id(), created_at=EARLY)
    assert status == 400
    assert _event(db, body["event_id"]) is None
    assert _sale(db, body["event_id"]) is None
    assert tuple(_inventory(db, mta)) == before


def test_ht07_fault_lifecycle(mta, db):
    raised = _accepted(mta, "ERROR_SET", {"error_code": "COIN_JAM"})
    _time(db, raised, EARLY)
    assert _fault(db, mta)["occurred_at"] == EARLY
    if _timed(db):
        assert _fault(db, mta)["status"] == "ACTIVE"
    cleared = _accepted(mta, "ERROR_CLEAR", {"error_code": "COIN_JAM"}, LATE)
    _time(db, cleared, LATE)
    fault = _fault(db, mta)
    assert (fault["occurred_at"], fault["cleared_at"]) == (EARLY, LATE)
    assert (fault["set_event_id"], fault["clear_event_id"]) == (
        raised["event_id"], cleared["event_id"],
    )
    if _timed(db):
        assert fault["status"] == "CLEARED"
    assert db.execute(
        "SELECT active_error FROM devices WHERE device_id=?", (mta.device_id,),
    ).fetchone()[0] == "NONE"


def test_ht08_reverse_fault_time(mta, db):
    _accepted(mta, "ERROR_SET", {"error_code": "COIN_JAM"}, LATE)
    before = tuple(_fault(db, mta))
    body, status, _ = mta.event("ERROR_CLEAR", {"error_code": "COIN_JAM"}, created_at=EARLY)
    assert status == 400
    assert _event(db, body["event_id"]) is None
    assert tuple(_fault(db, mta)) == before


def test_ht09_late_event(mta, db):
    first = _accepted(mta, "LOAD", {"product_id": "COLA", "quantity": 1}, LATE)
    second = _accepted(mta, "LOAD", {"product_id": "COLA", "quantity": 2}, EARLY)
    first_row = _time(db, first, LATE)
    second_row = _time(db, second, EARLY)
    assert _inventory(db, mta)["quantity"] == 3
    if _timed(db):
        assert second_row["received_at"] != EARLY
        assert _inventory(db, mta)["updated_at"] == max(
            first_row["received_at"], second_row["received_at"],
        )


def test_ht10_monitor_nullable_time(mta, db, server_url):
    timed = _timed(db)
    if timed:
        # Seed v2 history only in the disposable HTTP fixture. This is a read
        # compatibility test, not a claim that v2 HTTP ingestion is available.
        ids = [f"{mta.device_id}-E{number:010d}" for number in range(1, 5)]
        with db:
            for number, (event_id, kind, data, session) in enumerate(zip(
                ids, ("ERROR_SET", "ERROR_CLEAR", "ERROR_SET", "SALE"),
                ({"error_code": "COIN_JAM"}, {"error_code": "COIN_JAM"},
                 {"error_code": "COOLING_FAIL"}, SALE),
                (None, None, None, "HT10"), strict=True,
            ), 1):
                db.execute(
                    "INSERT INTO events (event_id,device_id,event_type,session_id,data,"
                    "api_version,event_seq,boot_id,boot_seq,uptime_ms,received_at) "
                    "VALUES (?,?,?,?,?,2,?,?,1,?,?)",
                    (event_id, mta.device_id, kind, session, json.dumps(data),
                     number, "a" * 32, number, LATE),
                )
            db.execute(
                "INSERT INTO device_errors (device_id,error_code,set_event_id,clear_event_id,status) "
                "VALUES (?,'COIN_JAM',?,?,'CLEARED')", (mta.device_id, ids[0], ids[1]),
            )
            db.execute(
                "INSERT INTO device_errors (device_id,error_code,set_event_id,status) "
                "VALUES (?,'COOLING_FAIL',?,'ACTIVE')", (mta.device_id, ids[2]),
            )
            db.execute(
                "INSERT INTO sales (device_id,session_id,product_id,price,payment,dispense,event_id,received_at) "
                "VALUES (?,'HT10','COLA',150,'SUCCESS','SUCCESS',?,?)", (mta.device_id, ids[3], LATE),
            )
            db.execute("UPDATE devices SET active_error='COOLING_FAIL' WHERE device_id=?", (mta.device_id,))
    else:
        _accepted(mta, "LOAD", {"product_id": "COLA", "quantity": 1})
        _accepted(mta, "SALE", SALE, session_id=new_id())
        _accepted(mta, "ERROR_SET", {"error_code": "COIN_JAM"})
        _accepted(mta, "ERROR_CLEAR", {"error_code": "COIN_JAM"}, LATE)
        _accepted(mta, "ERROR_SET", {"error_code": "COOLING_FAIL"}, LATE)
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
    )
    opener.addheaders = [("Origin", server_url)]
    credentials = urllib.parse.urlencode({"username": "admin", "password": ADMIN_PASSWORD})
    opener.open(server_url + "/login", credentials.encode()).close()
    url = f"{server_url}/api/v1/monitor/{mta.device_id}"
    with opener.open(url) as response:
        legacy = json.load(response)
    with opener.open(url + "?include_fault_status=true") as response:
        extended = json.load(response)
    assert set(legacy) == set(extended)
    assert legacy["sales"] == extended["sales"]
    assert legacy["sales"][0]["sold_at"] == (None if timed else EARLY)
    assert all("status" not in row for row in legacy["errors"])
    errors = {row["error_code"]: row for row in extended["errors"]}
    assert errors["COIN_JAM"]["status"] == "CLEARED"
    assert errors["COOLING_FAIL"]["status"] == "ACTIVE"
    assert errors["COIN_JAM"]["cleared_at"] == (None if timed else LATE)
    assert errors["COOLING_FAIL"]["cleared_at"] is None
    if timed:
        assert all(row["occurred_at"] is None for row in errors.values())

@pytest.mark.parametrize("when", [
    "2026-01-01T08:00:00+00:60",
    "2026-01-01T08:00:00-00:60",
    "2026-01-01T08:00:00+24:00",
    "2026-02-30T08:00:00Z",
    "0001-01-01T00:00:00+01:00",
])
def test_e8_f03_invalid_new_time(mta, db, when):
    before = tuple(_inventory(db, mta))
    body, status, _ = mta.event("LOAD", {"product_id": "COLA", "quantity": 1}, created_at=when)
    assert status in (400, 422)
    assert _event(db, body["event_id"]) is None
    assert tuple(_inventory(db, mta)) == before


def test_e8_f02_early_sale_retry(stocked, db):
    when = "0001-01-01T00:00:00.000000Z"
    body = _accepted(stocked, "SALE", SALE, when, new_id())
    _time(db, body, when)
    assert _sale(db, body["event_id"])["sold_at"] == when
    before = tuple(_inventory(db, stocked))
    assert stocked.post(ROUTE, body) == (
        200, {"status": "already_accepted", "event_id": body["event_id"]},
    )
    assert tuple(_inventory(db, stocked)) == before
    assert _inventory(db, stocked)["quantity"] == 4


def test_e8_f03_invalid_conflicting_time(mta, db):
    body = _accepted(mta, "LOAD", {"product_id": "COLA", "quantity": 1})
    before = tuple(_event(db, body["event_id"])), tuple(_inventory(db, mta))
    status, _ = mta.post(ROUTE, {**body, "created_at": "2026-01-01T08:00:00+00:60"})
    assert status in (400, 422)
    assert before == (tuple(_event(db, body["event_id"])), tuple(_inventory(db, mta)))
    assert db.execute(
        "SELECT COUNT(*) FROM event_conflicts WHERE event_id=?", (body["event_id"],),
    ).fetchone()[0] == 0


def test_e8_f03_legacy_identical_retry_service(mta, db, monkeypatch):
    # Exercise the legacy comparison branch even if Pydantic rejects the raw
    # malformed offset at the HTTP boundary. No raw wire history is available.
    from mta_project.models import DeviceEvent
    from mta_project.services.events import process_event

    body = _accepted(mta, "LOAD", {"product_id": "COLA", "quantity": 1},
                     "2026-01-01T07:00:00Z")
    monkeypatch.setenv("MTA_DB_PATH", str(db.execute("PRAGMA database_list").fetchone()[2]))
    before = tuple(_event(db, body["event_id"])), tuple(_inventory(db, mta))
    assert process_event(
        DeviceEvent(**body), raw_created_at="2026-01-01T08:00:00+00:60",
    ) == {"status": "already_accepted", "event_id": body["event_id"]}
    assert before == (tuple(_event(db, body["event_id"])), tuple(_inventory(db, mta)))

