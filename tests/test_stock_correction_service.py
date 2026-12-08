"""CS-01 isolated schema-10 service contract tests."""

import sqlite3
from contextlib import closing
from dataclasses import replace

import pytest
from schema_fixtures import migrate_to_eight, migrate_to_nine

from mta_project.maintenance import migrations
from mta_project.maintenance.integrity import capture
from mta_project.services import stock_correction as sc
from mta_project.services.inventory import INTEGER_MAX, apply_delta

NOW = "2026-12-08T05:00:00.000000Z"
LATER = "2026-12-08T06:00:00.000000Z"
CID = "550e8400-e29b-41d4-a716-446655440000"
CID2 = "550e8400-e29b-41d4-a716-446655440001"
REQUEST = sc.CorrectionRequest(CID, "MTA-001", "COLA", 7, 0, 4, "OTHER", "Physical count")


@pytest.fixture
def make_db(tmp_path):
    def make(version):
        path = tmp_path / "correction.db"
        with closing(sqlite3.connect(path)) as conn, conn:
            for name in migrations.BASELINE_FILES:
                conn.executescript((migrations.RESOURCE_ROOT / name).read_text(encoding="utf-8"))
            conn.execute("INSERT INTO devices(device_id) VALUES ('MTA-001'),('MTA-002')")
            conn.execute("INSERT INTO products(product_id) VALUES ('COLA')")
            conn.execute("INSERT INTO inventory VALUES ('MTA-001','COLA',7)")
        if version:
            migrations.apply_baseline(path, tmp_path / "baseline.db")
        if version == 8:
            migrate_to_eight(path, tmp_path / "before.db")
        elif version == 9:
            migrate_to_nine(path, tmp_path / "before.db")
        elif version == 10:
            migrations.apply_pending(path, tmp_path / "before.db")
        assert migrations.inspect(path) == version
        return path
    return make


@pytest.fixture
def db(make_db, monkeypatch):
    monkeypatch.setattr(sc, "server_received_at", lambda: NOW)
    return make_db(10)


def auth(path, operator="engineer", environment="TEST"):
    return lambda action: sc.AuthorizedTarget(operator, environment, path)


def snap(path):
    with closing(sqlite3.connect(path)) as conn:
        return capture(conn), migrations._ledger(conn)


def stock(path):
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute("SELECT quantity,revision,updated_at FROM inventory").fetchone()


def seed_refs(path, device):
    event = device + "-E0000000003"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(
            "INSERT INTO events(event_id,device_id,event_type,created_at,data,api_version,"
            "event_seq,boot_id,boot_seq,uptime_ms,device_time) VALUES (?,?,'LOAD',?,'{}',2,3,?,1,0,?)",
            (event, device, NOW, "a" * 32, NOW),
        )
        conn.execute(
            "INSERT INTO event_sequence_gaps(gap_id,device_id,seq_from,seq_to,detected_at,detected_by_event_id) "
            "VALUES (1,?,1,2,?,?)", (device, NOW, event),
        )
        conn.execute(
            "INSERT INTO event_conflicts(conflict_id,device_id,conflict_type,event_id,original_event_id,"
            "original_payload,incoming_payload,conflict_hash,first_seen_at,last_seen_at) "
            "VALUES (1,?,'EVENT_ID_CONFLICT',?,?,'{}','{}',?,?,?)",
            (device, event, event, "a" * 64, NOW, NOW),
        )


def test_success_preview_history(db):
    before, ledger = snap(db)
    preview = sc.preview_correction(auth(db), "MTA-001", "COLA")
    assert preview.status == "preview"
    assert preview.inventory == sc.InventoryState("MTA-001", "COLA", 7, 0, None)
    assert sc.get_correction(auth(db), CID).status == "correction_not_found"
    assert snap(db) == (before, ledger)
    result = sc.apply_correction(auth(db), REQUEST)
    assert result.status == "applied"
    assert result.record == sc.CorrectionRecord(
        CID, "MTA-001", "COLA", 7, 4, 0, 1, "OTHER", "Physical count", "engineer", NOW, None, None, None,
    )
    assert result.record.delta == -3
    assert stock(db) == (4, 1, NOW)
    assert sc.get_correction(auth(db), CID).record == result.record
    after, actual_ledger = snap(db)
    assert actual_ledger == ledger
    assert {k for k in before if before[k] != after[k]} == {"inventory", "stock_corrections"}


def test_replay_after_sale(db):
    result = sc.apply_correction(auth(db), REQUEST)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        apply_delta(conn.cursor(), "MTA-001", "COLA", -1, timestamp=LATER)
    before = snap(db)
    replay = sc.apply_correction(auth(db), REQUEST)
    assert replay.status == "already_applied" and replay.record == result.record
    assert stock(db) == (3, 2, LATER)
    assert snap(db) == before


@pytest.mark.parametrize("changes", [
    {"new_quantity": 5}, {"expected_quantity": 6}, {"expected_revision": 1},
    {"reason_code": "ACCOUNTING_ERROR"}, {"reason": "Physical count "},
    {"notes": ""}, {"related_conflict_id": 1}, {"related_gap_id": 1},
    {"device_id": "MTA-002"}, {"product_id": "OTHER"},
])
def test_id_conflict(db, changes):
    assert sc.apply_correction(auth(db), REQUEST).status == "applied"
    before = snap(db)
    assert sc.apply_correction(auth(db), replace(REQUEST, **changes)).status == "correction_conflict"
    assert snap(db) == before


def test_operator_conflict(db):
    assert sc.apply_correction(auth(db), REQUEST).status == "applied"
    before = snap(db)
    assert sc.apply_correction(auth(db, "another"), REQUEST).status == "correction_conflict"
    assert snap(db) == before


@pytest.mark.parametrize("changes", [
    {"correction_id": "bad"}, {"correction_id": CID.upper()},
    {"device_id": "bad id"}, {"product_id": ""},
    {"new_quantity": -1}, {"new_quantity": INTEGER_MAX + 1}, {"new_quantity": True},
    {"expected_quantity": 7.0}, {"expected_revision": False},
    {"reason_code": "UNKNOWN"}, {"reason": " \t"}, {"reason": "\0bad"},
    {"reason": "\ud800"}, {"notes": "\ud800"}, {"notes": 1}, {"notes": "\0"},
    {"related_conflict_id": True}, {"related_gap_id": -1},
])
def test_invalid(db, changes):
    before = snap(db)
    assert sc.apply_correction(auth(db), replace(REQUEST, **changes)).status == "invalid_parameters"
    assert snap(db) == before


@pytest.mark.parametrize("changes,status", [
    ({"expected_quantity": 6}, "stale_inventory"),
    ({"expected_revision": 1}, "stale_inventory"),
    ({"new_quantity": 7}, "no_change"),
    ({"device_id": "MTA-002"}, "inventory_not_found"),
    ({"related_conflict_id": 1}, "invalid_reference"),
    ({"related_gap_id": 1}, "invalid_reference"),
    ({"expected_revision": 1, "new_quantity": 7}, "stale_inventory"),
    ({"new_quantity": 7, "related_gap_id": 1}, "no_change"),
])
def test_rejections(db, changes, status):
    before = snap(db)
    assert sc.apply_correction(auth(db), replace(REQUEST, **changes)).status == status
    assert snap(db) == before


@pytest.mark.parametrize("device,status", [("MTA-001", "applied"), ("MTA-002", "invalid_reference")])
def test_refs(db, device, status):
    seed_refs(db, device)
    before, ledger = snap(db)
    result = sc.apply_correction(auth(db), replace(REQUEST, related_conflict_id=1, related_gap_id=1))
    assert result.status == status
    after, actual_ledger = snap(db)
    assert actual_ledger == ledger
    changed = {k for k in before if before[k] != after[k]}
    assert changed == ({"inventory", "stock_corrections"} if status == "applied" else set())


@pytest.mark.parametrize("environment", ["PROD", "UNKNOWN"])
def test_environment_denied(db, environment):
    before = snap(db)
    assert sc.apply_correction(auth(db, environment=environment), REQUEST).status == "access_denied"
    assert snap(db) == before


def test_auth_priority_and_reauth(db):
    calls = []
    def authorize(action):
        calls.append(action)
        return sc.AuthorizedTarget("engineer", "TEST", db) if action == "preview" else None
    before = snap(db)
    assert sc.preview_correction(authorize, "MTA-001", "COLA").status == "preview"
    assert sc.apply_correction(authorize, replace(REQUEST, correction_id="bad")).status == "access_denied"
    assert sc.get_correction(authorize, CID).status == "access_denied"
    assert calls == ["preview", "apply", "history"]
    assert snap(db) == before


@pytest.mark.parametrize("version", [0, 1, 8, 9])
def test_old_schema(make_db, version):
    path = make_db(version)
    before = snap(path)
    assert sc.apply_correction(auth(path), REQUEST).status == "storage_error"
    assert sc.preview_correction(auth(path), "MTA-001", "COLA").status == "storage_error"
    assert sc.get_correction(auth(path), CID).status == "storage_error"
    assert snap(path) == before


def test_missing_db(tmp_path):
    path = tmp_path / "missing.db"
    assert sc.apply_correction(auth(path), REQUEST).status == "storage_error"
    assert not path.exists()


def test_revision_overflow(db):
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE inventory SET revision=?", (INTEGER_MAX,))
    before = snap(db)
    assert sc.apply_correction(auth(db), replace(REQUEST, expected_revision=INTEGER_MAX)).status == "storage_error"
    assert snap(db) == before


def test_clock_and_aba(db):
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.cursor()
        apply_delta(cur, "MTA-001", "COLA", 1, timestamp=LATER)
        apply_delta(cur, "MTA-001", "COLA", -1, timestamp=LATER)
    before = snap(db)
    assert sc.apply_correction(auth(db), REQUEST).status == "stale_inventory"
    assert snap(db) == before
    result = sc.apply_correction(auth(db), replace(REQUEST, expected_revision=2))
    assert result.status == "applied"
    assert result.record is not None
    assert result.record.applied_at == NOW
    assert stock(db) == (4, 3, LATER)


@pytest.mark.parametrize("phase", ["before_update", "after_update", "commit"])
def test_rollback_and_retry(db, monkeypatch, phase):
    original = sc.apply_absolute
    def inject(cur, *args, **kwargs):
        if phase == "before_update":
            raise sqlite3.OperationalError("Injected after history insert")
        result = original(cur, *args, **kwargs)
        if phase == "after_update":
            raise sqlite3.OperationalError("Injected after inventory update")
        def authorizer(action, arg1, arg2, database, trigger):
            if action == sqlite3.SQLITE_TRANSACTION and arg1 == "COMMIT":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        cur.connection.set_authorizer(authorizer)
        return result
    before = snap(db)
    monkeypatch.setattr(sc, "apply_absolute", inject)
    assert sc.apply_correction(auth(db), REQUEST).status == "storage_error"
    assert snap(db) == before
    monkeypatch.setattr(sc, "apply_absolute", original)
    assert sc.apply_correction(auth(db), REQUEST).status == "applied"


def test_compensation(db):
    first = sc.apply_correction(auth(db), REQUEST)
    second = sc.apply_correction(auth(db), replace(
        REQUEST, correction_id=CID2, expected_quantity=4, expected_revision=1, new_quantity=7,
    ))
    assert first.status == second.status == "applied"
    assert stock(db) == (7, 2, NOW)
    assert sc.get_correction(auth(db), CID).record == first.record
