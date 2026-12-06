"""Sequence planning on disposable, explicitly migrated schema 6 databases."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from fastapi import HTTPException
from schema_fixtures import migrate_to_seven, migrate_to_six

from mta_project.maintenance.migrations import (
    BASELINE_FILES,
    ROOT,
    apply_baseline,
)
from mta_project.models import DeviceEvent
from mta_project.services import conflicts
from mta_project.services.event_classifier import EventDecision, classify_v2
from mta_project.services.event_normalizer import (
    canonical_json,
    canonical_v2,
    parse_json,
)
from mta_project.services.event_sequence import (
    MAX_EVENT_SEQUENCE,
    MAX_SAFE_INTEGER,
    SequenceKind,
    SequenceMetadata,
    get_gap_progress,
    list_gaps,
    plan_sequence,
    record_sequence,
    resolve_gap,
)
from mta_project.services.events import process_event

NOW = datetime(2026, 12, 6, 8, tzinfo=UTC)


@pytest.fixture
def sequence_conn(tmp_path):
    path = tmp_path / "sequence.db"
    with closing(sqlite3.connect(path)) as conn, conn:
        for script in BASELINE_FILES:
            conn.executescript((ROOT / script).read_text(encoding="utf-8"))
        for device in ("MTA-001", "MTA-002"):
            conn.execute("INSERT INTO devices (device_id) VALUES (?)", (device,))
        conn.execute(
            "INSERT INTO events (event_id, device_id, event_type, created_at, data) "
            "VALUES ('MTA-001-E0000000001', 'MTA-001', 'LOAD', '2026-12-06T08:00:00Z', '{}')"
        )
    apply_baseline(path, tmp_path / "baseline.db")
    migrate_to_six(path, tmp_path / "before.db")
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        yield conn


def _metadata(number):
    return SequenceMetadata(number, "a" * 32, 1, 0)


def _insert(cur, device, metadata):
    event_id = metadata.event_id(device)
    cur.execute(
        "INSERT INTO events (event_id, device_id, event_type, created_at, data, "
        "api_version, event_seq, boot_id, boot_seq, uptime_ms) "
        "VALUES (?, ?, 'LOAD', '2026-12-06T08:00:00Z', '{}', 2, ?, ?, ?, ?)",
        (event_id, device, metadata.event_seq, metadata.boot_id, metadata.boot_seq, metadata.uptime_ms),
    )
    return event_id


def _accept(conn, number, device="MTA-001"):
    with conn, closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        meta = _metadata(number)
        plan = plan_sequence(cur, device, meta)
        event_id = _insert(cur, device, meta)
        record_sequence(cur, plan, event_id, NOW)
        assert conn.in_transaction
        return plan


@pytest.mark.parametrize("number", [0, -1, MAX_EVENT_SEQUENCE + 1, True, 1.0, "1"])
def test_invalid_sequence(number):
    with pytest.raises((TypeError, ValueError)):
        _metadata(number)


@pytest.mark.parametrize(("boot_id", "boot_seq", "uptime"), [
    ("A" * 32, 1, 0),
    ("a" * 31, 1, 0),
    ("a" * 32, False, 0),
    ("a" * 32, 0, 0),
    ("a" * 32, MAX_SAFE_INTEGER + 1, 0),
    ("a" * 32, 1, -1),
    ("a" * 32, 1, True),
    ("a" * 32, 1, MAX_SAFE_INTEGER + 1),
])
def test_invalid_boot_metadata(boot_id, boot_seq, uptime):
    with pytest.raises((TypeError, ValueError)):
        SequenceMetadata(1, boot_id, boot_seq, uptime)


def test_metadata_boundaries():
    meta = SequenceMetadata(MAX_EVENT_SEQUENCE, "f" * 32, MAX_SAFE_INTEGER, MAX_SAFE_INTEGER)
    assert meta.event_id("MTA-001") == "MTA-001-E9999999999"


def test_first_next_late_and_independent_devices(sequence_conn):
    conn = sequence_conn
    assert _accept(conn, 5000).kind == SequenceKind.FIRST
    assert _accept(conn, 5001).kind == SequenceKind.NEXT
    assert _accept(conn, 4998).kind == SequenceKind.LATE
    assert _accept(conn, 5001, "MTA-002").kind == SequenceKind.FIRST
    assert conn.execute("SELECT COUNT(*) FROM event_sequence_gaps").fetchone() == (0,)
    with conn, closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        occupied = plan_sequence(cur, "MTA-001", _metadata(5001))
        assert occupied.kind == SequenceKind.OCCUPIED
        assert occupied.existing_event_id == "MTA-001-E0000005001"
        assert occupied.previous_max == 5001
        with pytest.raises(ValueError, match="Occupied"):
            record_sequence(cur, occupied, occupied.existing_event_id, NOW)


def test_large_gap_and_late(sequence_conn):
    conn = sequence_conn
    _accept(conn, 2)
    assert _accept(conn, MAX_EVENT_SEQUENCE).gap == (3, MAX_EVENT_SEQUENCE - 1)
    assert _accept(conn, 104).kind == SequenceKind.LATE
    assert conn.execute(
        "SELECT seq_from, seq_to, status FROM event_sequence_gaps"
    ).fetchall() == [(3, MAX_EVENT_SEQUENCE - 1, "PARTIAL")]


def test_multiple_gaps(sequence_conn):
    conn = sequence_conn
    for number in (100, 105, 110, 103):
        _accept(conn, number)
    assert conn.execute(
        "SELECT seq_from, seq_to FROM event_sequence_gaps ORDER BY seq_from"
    ).fetchall() == [(101, 104), (106, 109)]


def test_caller_rollback(sequence_conn):
    conn = sequence_conn
    _accept(conn, 100)
    with closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        meta = _metadata(105)
        plan = plan_sequence(cur, "MTA-001", meta)
        event_id = _insert(cur, "MTA-001", meta)
        record_sequence(cur, plan, event_id, NOW)
        assert conn.in_transaction
        conn.rollback()
    assert conn.execute("SELECT MAX(event_seq) FROM events").fetchone() == (100,)
    assert conn.execute("SELECT COUNT(*) FROM event_sequence_gaps").fetchone() == (0,)


def test_requires_transaction_and_inserted_event(sequence_conn):
    conn = sequence_conn
    with closing(conn.cursor()) as cur:
        with pytest.raises(RuntimeError, match="transaction"):
            plan_sequence(cur, "MTA-001", _metadata(100))
        with conn:
            cur.execute("BEGIN IMMEDIATE")
            plan = plan_sequence(cur, "MTA-001", _metadata(100))
            with pytest.raises(ValueError, match="not inserted"):
                record_sequence(cur, plan, "MTA-001-E0000000100", NOW)


def test_stale_plan_refused(sequence_conn):
    conn = sequence_conn
    _accept(conn, 100)
    with pytest.raises(ValueError, match="stale"), conn, closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        plan = plan_sequence(cur, "MTA-001", _metadata(110))
        _insert(cur, "MTA-001", _metadata(105))
        event_id = _insert(cur, "MTA-001", _metadata(110))
        record_sequence(cur, plan, event_id, NOW)
    assert conn.execute("SELECT MAX(event_seq) FROM events").fetchone() == (100,)


def test_gap_recovery_lifecycle(sequence_conn):
    conn = sequence_conn
    _accept(conn, 100)
    _accept(conn, 104)
    with closing(conn.cursor()) as cur:
        gap = list_gaps(cur, "MTA-001")[0]
        assert (gap.status, gap.total_count, gap.recovered_count, gap.remaining_count) == ("OPEN", 3, 0, 3)
        _accept(conn, 103)
        partial = get_gap_progress(cur, gap.gap_id)
        assert partial is not None
        assert (partial.status, partial.recovered_count, partial.remaining_count) == ("PARTIAL", 1, 2)
        assert partial.closed_at is None
        _accept(conn, 101)
        _accept(conn, 102)
        recovered = get_gap_progress(cur, gap.gap_id)
        assert recovered is not None
        assert (recovered.status, recovered.recovered_count, recovered.remaining_count) == ("RECOVERED", 3, 0)
        assert recovered.closed_at == "2026-12-06T08:00:00.000000Z"
        assert recovered.closed_by is None and recovered.resolution_note is None
        assert (recovered.seq_from, recovered.seq_to, recovered.detected_by_event_id) == (
            gap.seq_from, gap.seq_to, gap.detected_by_event_id,
        )


def test_single_number_gap(sequence_conn):
    conn = sequence_conn
    for number in (100, 102, 101):
        _accept(conn, number)
    with closing(conn.cursor()) as cur:
        gap = list_gaps(cur, "MTA-001")[0]
        assert (gap.status, gap.remaining_count) == ("RECOVERED", 0)


@pytest.mark.parametrize("partial", [False, True])
def test_resolved_gap_accepts_late_events(sequence_conn, partial):
    conn = sequence_conn
    _accept(conn, 100)
    _accept(conn, 103)
    if partial:
        _accept(conn, 101)
    with conn, closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        gap = list_gaps(cur, "MTA-001")[0]
        resolve_gap(cur, gap.gap_id, closed_by="engineer", resolution_note="Reconciled", now=NOW)
    if not partial:
        _accept(conn, 101)
    _accept(conn, 102)
    with closing(conn.cursor()) as cur:
        result = get_gap_progress(cur, gap.gap_id)
        assert result is not None
        assert (result.status, result.remaining_count) == ("RESOLVED", 0)
        assert (result.closed_by, result.resolution_note, result.closed_at) == (
            "engineer", "Reconciled", "2026-12-06T08:00:00.000000Z",
        )
        with conn:
            cur.execute("BEGIN IMMEDIATE")
            with pytest.raises(ValueError, match="already closed"):
                resolve_gap(cur, gap.gap_id, closed_by="other", resolution_note="Changed", now=NOW)


def test_recovery_rollback(sequence_conn):
    conn = sequence_conn
    _accept(conn, 100)
    _accept(conn, 102)
    with closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        meta = _metadata(101)
        plan = plan_sequence(cur, "MTA-001", meta)
        record_sequence(cur, plan, _insert(cur, "MTA-001", meta), NOW)
        assert list_gaps(cur, "MTA-001")[0].status == "RECOVERED"
        conn.rollback()
        gap = list_gaps(cur, "MTA-001")[0]
        assert (gap.status, gap.remaining_count, gap.closed_at) == ("OPEN", 1, None)


def test_gap_device_scope_and_pagination(sequence_conn):
    conn = sequence_conn
    for device in ("MTA-001", "MTA-002"):
        for number in (100, 103, 106):
            _accept(conn, number, device)
    _accept(conn, 101)
    with closing(conn.cursor()) as cur:
        assert [g.status for g in list_gaps(cur, "MTA-001")] == ["PARTIAL", "OPEN"]
        assert [g.status for g in list_gaps(cur, "MTA-002")] == ["OPEN", "OPEN"]
        assert list_gaps(cur, "MTA-001", limit=1, offset=1)[0].seq_from == 104
        assert get_gap_progress(cur, -1) is None


def test_resolution_validation_and_rollback(sequence_conn):
    conn = sequence_conn
    _accept(conn, 100)
    _accept(conn, 102)
    with closing(conn.cursor()) as cur:
        gap = list_gaps(cur, "MTA-001")[0]
        with pytest.raises(RuntimeError, match="transaction"):
            resolve_gap(cur, gap.gap_id, closed_by="engineer", resolution_note="Note", now=NOW)
        cur.execute("BEGIN IMMEDIATE")
        with pytest.raises(ValueError, match="required"):
            resolve_gap(cur, gap.gap_id, closed_by=" ", resolution_note="Note", now=NOW)
        with pytest.raises(ValueError, match="not found"):
            resolve_gap(cur, -1, closed_by="engineer", resolution_note="Note", now=NOW)
        with pytest.raises(ValueError, match="precedes"):
            resolve_gap(cur, gap.gap_id, closed_by="engineer", resolution_note="Note",
                        now=datetime(2026, 12, 5, tzinfo=UTC))
        resolve_gap(cur, gap.gap_id, closed_by="engineer", resolution_note="Note", now=NOW)
        conn.rollback()
        assert list_gaps(cur, "MTA-001")[0].status == "OPEN"


def test_recovered_gap_cannot_be_resolved(sequence_conn):
    conn = sequence_conn
    for number in (100, 102, 101):
        _accept(conn, number)
    with conn, closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        gap = list_gaps(cur, "MTA-001")[0]
        with pytest.raises(ValueError, match="already closed"):
            resolve_gap(cur, gap.gap_id, closed_by="engineer", resolution_note="Note", now=NOW)
        assert list_gaps(cur, "MTA-001")[0] == gap


def _classify(cur, number, *, device="MTA-001", event_id=None, data=None):
    meta = _metadata(number)
    return classify_v2(
        cur, event_id if event_id is not None else meta.event_id(device),
        device, "LOAD", None, NOW, {} if data is None else data, meta,
    )


@pytest.mark.parametrize(("number", "event_id", "expected"), [
    (100, "MTA-001-E0000000100", EventDecision.IDENTICAL),
    (100, "OTHER-ID", EventDecision.EVENT_SEQUENCE_CONFLICT),
    (101, "MTA-001-E0000000100", EventDecision.EVENT_ID_CONFLICT),
    (100, "MTA-001-E0000000001", EventDecision.EVENT_ID_CONFLICT),
    (101, "OTHER-ID", EventDecision.INVALID_ID),
    (1, "MTA-001-E0000000001", EventDecision.EVENT_ID_CONFLICT),
    (101, "MTA-001-E0000000101", EventDecision.NEW),
])
def test_classification_priority(sequence_conn, number, event_id, expected):
    conn = sequence_conn
    _accept(conn, 100)
    before = conn.execute("SELECT * FROM events ORDER BY event_id").fetchall()
    with conn, closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        result = _classify(cur, number, event_id=event_id)
        assert result.decision == expected
        assert (result.plan is not None) == (expected == EventDecision.NEW)
        assert conn.in_transaction
        assert cur.execute("SELECT * FROM events ORDER BY event_id").fetchall() == before
        assert cur.execute("SELECT COUNT(*) FROM event_sequence_gaps").fetchone() == (0,)
        assert cur.execute("SELECT COUNT(*) FROM event_conflicts").fetchone() == (0,)


def test_classification_changed_payload(sequence_conn):
    conn = sequence_conn
    _accept(conn, 100)
    with conn, closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        result = _classify(cur, 100, data={"quantity": 2})
        assert result.decision == EventDecision.EVENT_ID_CONFLICT
        assert result.original is not None
        assert result.original != result.incoming


@pytest.mark.parametrize("event_id", ["MTA-001-E0000000100", "OTHER-ID"])
def test_classification_uncomparable_history(sequence_conn, event_id):
    conn = sequence_conn
    _accept(conn, 100)
    with conn, closing(conn.cursor()) as cur:
        cur.execute("DROP TRIGGER events_v2_update_guard")
        cur.execute("UPDATE events SET data=? WHERE event_seq=100", ('{"x":1,"x":2}',))
    with conn, closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        result = _classify(cur, 100, event_id=event_id)
        assert result.decision == EventDecision.UNCOMPARABLE
        assert result.original is None and result.plan is None


def test_classification_independent_device(sequence_conn):
    conn = sequence_conn
    _accept(conn, 100)
    with conn, closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        result = _classify(cur, 100, device="MTA-002")
        assert result.decision == EventDecision.NEW
        assert result.plan is not None
        assert result.plan.kind == SequenceKind.FIRST


def test_classification_transaction_and_unsafe_identity(sequence_conn):
    conn = sequence_conn
    with closing(conn.cursor()) as cur:
        with pytest.raises(RuntimeError, match="transaction"):
            _classify(cur, 100)
        with conn:
            cur.execute("BEGIN IMMEDIATE")
            with pytest.raises(ValueError, match="identity"):
                _classify(cur, 100, event_id="unsafe id")
            assert conn.in_transaction


def test_classification_plan_used_for_gap(sequence_conn):
    conn = sequence_conn
    _accept(conn, 100)
    with conn, closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        result = _classify(cur, 105)
        assert result.decision == EventDecision.NEW
        assert result.plan is not None
        assert result.plan.gap == (101, 104)
        record_sequence(cur, result.plan, _insert(cur, "MTA-001", _metadata(105)), NOW)
        assert list_gaps(cur, "MTA-001")[0].status == "OPEN"


@pytest.fixture
def sequence_registry(sequence_conn, monkeypatch):
    path = sequence_conn.execute("PRAGMA database_list").fetchone()[2]
    monkeypatch.setenv("MTA_DB_PATH", path)
    with sequence_conn:
        sequence_conn.execute("INSERT INTO products (product_id) VALUES ('COLA')")
    _accept(sequence_conn, 100)
    return sequence_conn


def _conflict_candidate(conn, **kwargs):
    with conn, closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        return _classify(cur, 100, **kwargs)


def test_v2_registry_groups_sequence_conflict(sequence_registry):
    conn = sequence_registry
    result = _conflict_candidate(conn, event_id="OTHER-ID")
    first = conflicts.register_classified_conflict(result)
    assert conflicts.register_classified_conflict(result) == first
    assert conn.execute(
        "SELECT conflict_type, occurrence_count FROM event_conflicts"
    ).fetchall() == [("EVENT_SEQUENCE_CONFLICT", 2)]
    assert conn.execute("SELECT COUNT(*) FROM event_conflict_history").fetchone() == (1,)
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone() == (2,)


def test_v2_registry_redacts_extra_data(sequence_registry):
    conn = sequence_registry
    result = _conflict_candidate(conn, event_id="OTHER-ID", data={"token": "SYNTHETIC_SECRET"})
    first = conflicts.register_classified_conflict(result)
    assert conflicts.register_classified_conflict(result) != first
    for (payload,) in conn.execute("SELECT incoming_payload FROM event_conflicts"):
        assert "SYNTHETIC_SECRET" not in payload and "token" not in payload
        assert '"redacted":true' in payload
        assert '"event_seq":100' in payload


def test_v2_registry_id_conflict(sequence_registry):
    conn = sequence_registry
    result = _conflict_candidate(conn, data={"quantity": 2})
    conflicts.register_classified_conflict(result)
    assert conn.execute("SELECT conflict_type FROM event_conflicts").fetchone() == ("EVENT_ID_CONFLICT",)


def test_v2_registry_cross_version(sequence_registry):
    conn = sequence_registry
    with conn, closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        result = _classify(cur, 1)
    conflicts.register_classified_conflict(result)
    assert conn.execute("SELECT conflict_type FROM event_conflicts").fetchone() == ("EVENT_ID_CONFLICT",)


def test_v2_registry_rejects_nonconflict(sequence_registry):
    conn = sequence_registry
    result = _conflict_candidate(conn)
    with pytest.raises(ValueError, match="classified conflict"):
        conflicts.register_classified_conflict(result)
    assert conn.execute("SELECT COUNT(*) FROM event_conflicts").fetchone() == (0,)


def test_v2_registry_rechecks_source(sequence_registry):
    conn = sequence_registry
    result = _conflict_candidate(conn, event_id="OTHER-ID")
    with conn:
        conn.execute("DROP TRIGGER events_v2_update_guard")
        conn.execute("UPDATE events SET data='{\"quantity\":3}' WHERE event_seq=100")
    with pytest.raises(ValueError, match="source changed"):
        conflicts.register_classified_conflict(result)
    assert conn.execute("SELECT COUNT(*) FROM event_conflicts").fetchone() == (0,)


def test_v2_registry_history_failure(sequence_registry):
    conn = sequence_registry
    result = _conflict_candidate(conn, event_id="OTHER-ID")
    with conn:
        conn.execute(
            "CREATE TRIGGER fail_v2_history BEFORE INSERT ON event_conflict_history "
            "BEGIN SELECT RAISE(ABORT, 'simulated failure'); END"
        )
    with pytest.raises(sqlite3.IntegrityError, match="simulated failure"):
        conflicts.register_classified_conflict(result)
    assert conn.execute("SELECT COUNT(*) FROM event_conflicts").fetchone() == (0,)
    assert conn.execute("SELECT COUNT(*) FROM event_conflict_history").fetchone() == (0,)
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone() == (2,)


def test_v2_integration_concurrent_registry(sequence_registry):
    conn = sequence_registry
    result = _conflict_candidate(conn, event_id="OTHER-ID")
    barrier = Barrier(4, timeout=10)

    def register(_):
        barrier.wait()
        return conflicts.register_classified_conflict(result)

    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(register, range(8)))
    assert len(set(ids)) == 1
    assert conflicts.get_conflict(ids[0])["occurrence_count"] == 8
    assert len(conflicts.get_conflict_history(ids[0])) == 1


def test_v2_integration_hash_collision(sequence_registry, monkeypatch):
    conn = sequence_registry
    monkeypatch.setattr(conflicts, "fingerprint", lambda _: "a" * 64)
    first = _conflict_candidate(conn, event_id="OTHER-ID")
    second = _conflict_candidate(conn, event_id="ANOTHER-ID")
    cid = conflicts.register_classified_conflict(first)
    assert conflicts.register_classified_conflict(second) != cid
    assert conflicts.register_classified_conflict(first) == cid


def test_v2_integration_reopen(sequence_registry):
    result = _conflict_candidate(sequence_registry, event_id="OTHER-ID")
    cid = conflicts.register_classified_conflict(result)
    review = conflicts.start_review(cid, "engineer")
    conflicts.resolve_conflict(
        cid, "engineer", "checked",
        expected_occurrence_count=review["occurrence_count"],
        expected_history_id=review["latest_history_id"],
    )
    assert conflicts.register_classified_conflict(result) == cid
    assert conflicts.get_conflict(cid)["status"] == "OPEN"
    assert [r["new_status"] for r in conflicts.get_conflict_history(cid)] == [
        "OPEN", "UNDER_REVIEW", "RESOLVED", "OPEN",
    ]


def test_v2_integration_commit_failure(sequence_registry):
    conn = sequence_registry
    result = _conflict_candidate(conn, event_id="OTHER-ID")
    with conn:
        conn.execute("CREATE TABLE failure_parent (id INTEGER PRIMARY KEY)")
        conn.execute(
            "CREATE TABLE failure_child (id INTEGER REFERENCES failure_parent(id) "
            "DEFERRABLE INITIALLY DEFERRED)"
        )
        conn.execute(
            "CREATE TRIGGER fail_v2_commit AFTER INSERT ON event_conflict_history "
            "BEGIN INSERT INTO failure_child VALUES (1); END"
        )
    with pytest.raises(sqlite3.IntegrityError):
        conflicts.register_classified_conflict(result)
    for table in ("event_conflicts", "event_conflict_history", "failure_child"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)
    with conn:
        conn.execute("DROP TRIGGER fail_v2_commit")
    assert conflicts.register_classified_conflict(result) > 0


def test_v2_integration_priority_changed(sequence_registry):
    conn = sequence_registry
    result = _conflict_candidate(conn, event_id="OTHER-ID")
    with conn:
        conn.execute(
            "INSERT INTO events (event_id, device_id, event_type, created_at, data) "
            "VALUES ('OTHER-ID','MTA-001','LOAD','2026-12-06T08:00:00Z','{}')"
        )
    with pytest.raises(ValueError, match="classification"):
        conflicts.register_classified_conflict(result)
    assert conn.execute("SELECT COUNT(*) FROM event_conflicts").fetchone() == (0,)


def test_v2_integration_v1_cannot_ack_v2(sequence_registry):
    conn = sequence_registry
    data = {"product_id": "COLA", "quantity": 2}
    with conn:
        conn.execute("DROP TRIGGER events_v2_update_guard")
        conn.execute(
            "UPDATE events SET data=? WHERE event_seq=100", (canonical_json(data),),
        )
    event = DeviceEvent(
        event_id="MTA-001-E0000000100", device_id="MTA-001",
        event_type="LOAD", created_at=NOW, data=data,
    )
    with pytest.raises(HTTPException) as error:
        process_event(event)
    assert error.value.status_code == 409
    original, incoming = conn.execute(
        "SELECT original_payload,incoming_payload FROM event_conflicts"
    ).fetchone()
    assert parse_json(original)["api_version"] == 2
    assert parse_json(incoming)["api_version"] == 1


@pytest.mark.parametrize(("field", "value"), [
    ("boot_id", "SYNTHETIC_SECRET"),
    ("boot_seq", "SYNTHETIC_SECRET"),
    ("uptime_ms", "SYNTHETIC_SECRET"),
    ("event_seq", "SYNTHETIC_SECRET"),
])
def test_v2_integration_invalid_metadata(sequence_registry, field, value):
    result = _conflict_candidate(sequence_registry, event_id="OTHER-ID")
    incoming = parse_json(result.incoming)
    incoming[field] = value
    assert result.original is not None
    with pytest.raises((ValueError, TypeError)):
        conflicts.register_conflict("EVENT_SEQUENCE_CONFLICT", result.original, canonical_json(incoming))
    assert sequence_registry.execute("SELECT COUNT(*) FROM event_conflicts").fetchone() == (0,)


def test_v2_integration_long_identity(sequence_registry):
    conn = sequence_registry
    device = "A" * 64
    with conn:
        conn.execute("INSERT INTO devices (device_id) VALUES (?)", (device,))
    _accept(conn, 100, device)
    result = _conflict_candidate(conn, device=device, data={"quantity": 2})
    cid = conflicts.register_classified_conflict(result)
    assert len(conflicts.get_conflict(cid)["event_id"]) == 76


def test_v2_integration_accounting_unchanged(sequence_registry):
    conn = sequence_registry
    _accept(conn, 105)
    with conn:
        conn.execute("INSERT INTO inventory VALUES ('MTA-001','COLA',10)")
    tables = ("events", "sales", "inventory", "event_sequence_gaps")
    before = [conn.execute(f"SELECT * FROM {table}").fetchall() for table in tables]
    result = _conflict_candidate(conn, event_id="OTHER-ID")
    conflicts.register_classified_conflict(result)
    assert [conn.execute(f"SELECT * FROM {table}").fetchall() for table in tables] == before


def test_v2_integration_unsupported_schema(sequence_registry):
    result = _conflict_candidate(sequence_registry, event_id="OTHER-ID")
    with sequence_registry:
        sequence_registry.execute("DELETE FROM schema_migrations WHERE version>=5")
    with pytest.raises(sqlite3.OperationalError, match="schema 5"):
        conflicts.register_classified_conflict(result)
    assert sequence_registry.execute("SELECT COUNT(*) FROM event_conflicts").fetchone() == (0,)


def _parallel_sequences(conn, requests):
    path = conn.execute("PRAGMA database_list").fetchone()[2]
    barrier = Barrier(len(requests), timeout=10)

    def send(item):
        device, number = item
        with closing(sqlite3.connect(path, timeout=10)) as worker:
            worker.execute("PRAGMA foreign_keys = ON")
            barrier.wait()
            return _accept(worker, number, device)

    with ThreadPoolExecutor(max_workers=len(requests)) as pool:
        return list(pool.map(send, requests))


@pytest.mark.parametrize("repeat", range(3))
def test_e76_concurrent_delivery(sequence_conn, repeat):
    conn = sequence_conn
    start = 100 + repeat * 10
    _accept(conn, start)
    _parallel_sequences(conn, [("MTA-001", start + n) for n in (1, 2, 3, 4)])
    assert conn.execute(
        "SELECT event_seq FROM events WHERE event_seq IS NOT NULL ORDER BY event_seq"
    ).fetchall() == [(start + n,) for n in range(5)]
    with closing(conn.cursor()) as cur:
        assert all(g.status == "RECOVERED" and g.remaining_count == 0 for g in list_gaps(cur, "MTA-001"))


def test_e76_concurrent_gap_detection(sequence_conn):
    conn = sequence_conn
    _accept(conn, 100)
    _parallel_sequences(conn, [("MTA-001", 105), ("MTA-001", 110)])
    with closing(conn.cursor()) as cur:
        gaps = list_gaps(cur, "MTA-001")
        missing = {
            n for gap in gaps for n in range(gap.seq_from, gap.seq_to + 1)
            if n not in (105, 110)
        }
        assert missing == set(range(101, 110)) - {105}
        assert sum(g.remaining_count for g in gaps) == 8


def test_e76_concurrent_recovery(sequence_conn):
    conn = sequence_conn
    _accept(conn, 100)
    _accept(conn, 105)
    _parallel_sequences(conn, [("MTA-001", n) for n in range(101, 105)])
    with closing(conn.cursor()) as cur:
        gap = list_gaps(cur, "MTA-001")[0]
        assert (gap.status, gap.recovered_count, gap.remaining_count) == ("RECOVERED", 4, 0)


def test_e76_resolution_race(sequence_conn):
    conn = sequence_conn
    _accept(conn, 100)
    _accept(conn, 102)
    with closing(conn.cursor()) as cur:
        gap_id = list_gaps(cur, "MTA-001")[0].gap_id
    path = conn.execute("PRAGMA database_list").fetchone()[2]
    barrier = Barrier(2, timeout=10)

    def recover():
        with closing(sqlite3.connect(path, timeout=10)) as worker:
            worker.execute("PRAGMA foreign_keys = ON")
            barrier.wait()
            _accept(worker, 101)

    def resolve():
        with closing(sqlite3.connect(path, timeout=10)) as worker, worker:
            worker.execute("PRAGMA foreign_keys = ON")
            barrier.wait()
            worker.execute("BEGIN IMMEDIATE")
            with closing(worker.cursor()) as cur:
                try:
                    resolve_gap(cur, gap_id, closed_by="engineer", resolution_note="Checked", now=NOW)
                except ValueError as error:
                    assert str(error) == "Gap already closed"
                    return False
                return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        recovery = pool.submit(recover)
        resolution = pool.submit(resolve)
        recovery.result()
        resolved = resolution.result()
    with closing(conn.cursor()) as cur:
        gap = get_gap_progress(cur, gap_id)
        assert gap is not None
        assert gap.remaining_count == 0
        assert gap.status == ("RESOLVED" if resolved else "RECOVERED")
        assert gap.closed_by == ("engineer" if resolved else None)


@pytest.mark.parametrize("operation", ["INSERT", "UPDATE"])
def test_e76_gap_write_failure(sequence_conn, operation):
    conn = sequence_conn
    _accept(conn, 100)
    if operation == "UPDATE":
        _accept(conn, 103)
    number = 103 if operation == "INSERT" else 101
    with conn:
        conn.execute(
            f"CREATE TRIGGER fail_gap BEFORE {operation} ON event_sequence_gaps "
            "BEGIN SELECT RAISE(ABORT, 'simulated gap failure'); END"
        )
    tables = ("events", "event_sequence_gaps")
    before = [conn.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall() for table in tables]
    with pytest.raises(sqlite3.IntegrityError, match="simulated gap failure"):
        _accept(conn, number)
    assert [conn.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall() for table in tables] == before
    with conn:
        conn.execute("DROP TRIGGER fail_gap")
    _accept(conn, number)
    with closing(conn.cursor()) as cur:
        assert list_gaps(cur, "MTA-001")[0].status == ("OPEN" if operation == "INSERT" else "PARTIAL")


def test_e76_commit_failure(sequence_conn):
    conn = sequence_conn
    _accept(conn, 100)
    with conn:
        conn.execute("CREATE TABLE e76_parent (id INTEGER PRIMARY KEY)")
        conn.execute(
            "CREATE TABLE e76_child (id INTEGER REFERENCES e76_parent(id) DEFERRABLE INITIALLY DEFERRED)"
        )
        conn.execute(
            "CREATE TRIGGER fail_gap_commit AFTER INSERT ON event_sequence_gaps "
            "BEGIN INSERT INTO e76_child VALUES (1); END"
        )
    with pytest.raises(sqlite3.IntegrityError):
        _accept(conn, 105)
    assert conn.execute("SELECT MAX(event_seq) FROM events").fetchone() == (100,)
    for table in ("event_sequence_gaps", "e76_child"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)
    with conn:
        conn.execute("DROP TRIGGER fail_gap_commit")
    assert _accept(conn, 105).gap == (101, 104)


def test_e76_multiple_devices(sequence_conn):
    conn = sequence_conn
    for device in ("MTA-001", "MTA-002"):
        _accept(conn, 100, device)
    _parallel_sequences(conn, [("MTA-001", 103), ("MTA-002", 105)])
    _parallel_sequences(conn, [("MTA-001", 101), ("MTA-002", 102)])
    with closing(conn.cursor()) as cur:
        for device, maximum, missing in (("MTA-001", 103, 1), ("MTA-002", 105, 3)):
            assert cur.execute("SELECT MAX(event_seq) FROM events WHERE device_id=?", (device,)).fetchone() == (
                maximum,
            )
            assert sum(g.remaining_count for g in list_gaps(cur, device)) == missing


def test_e76_reopen_database(sequence_conn):
    conn = sequence_conn
    _accept(conn, 100)
    _accept(conn, 104)
    _accept(conn, 102)
    path = conn.execute("PRAGMA database_list").fetchone()[2]
    with closing(sqlite3.connect(path)) as reopened:
        reopened.execute("PRAGMA foreign_keys = ON")
        with closing(reopened.cursor()) as cur:
            assert list_gaps(cur, "MTA-001")[0].remaining_count == 2
        _accept(reopened, 101)
        _accept(reopened, 103)
    with closing(conn.cursor()) as cur:
        assert list_gaps(cur, "MTA-001")[0].status == "RECOVERED"


def test_e76_mixed_sale_session(sequence_registry):
    conn = sequence_registry
    source_id = "MTA-001-E0000000101"
    data = {"product_id": "COLA", "price": 150, "payment": "SUCCESS", "dispense": "SUCCESS"}
    with conn, closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        meta = _metadata(101)
        plan = plan_sequence(cur, "MTA-001", meta)
        cur.execute(
            "INSERT INTO events (event_id, device_id, event_type, session_id, created_at, data, "
            "api_version, event_seq, boot_id, boot_seq, uptime_ms) "
            "VALUES (?, 'MTA-001', 'SALE', 'S101', ?, ?, 2, 101, ?, 1, 0)",
            (source_id, NOW.isoformat(), canonical_json(data), meta.boot_id),
        )
        cur.execute(
            "INSERT INTO sales (event_id, device_id, session_id, product_id, price, payment, dispense, sold_at) "
            "VALUES (?, 'MTA-001', 'S101', 'COLA', 150, 'SUCCESS', 'SUCCESS', ?)",
            (source_id, NOW.isoformat()),
        )
        cur.execute("INSERT INTO inventory VALUES ('MTA-001','COLA',4)")
        record_sequence(cur, plan, source_id, NOW)
    tables = ("events", "sales", "inventory", "event_sequence_gaps")
    before = [conn.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall() for table in tables]
    event = DeviceEvent(
        event_id="LEGACY-RETRY", device_id="MTA-001", event_type="SALE",
        session_id="S101", created_at=NOW, data=data,
    )
    with pytest.raises(HTTPException) as error:
        process_event(event)
    assert error.value.status_code == 409
    assert conn.execute("SELECT conflict_type FROM event_conflicts").fetchone() == ("SESSION_CONFLICT",)
    assert [conn.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall() for table in tables] == before


@pytest.mark.parametrize("statement", [
    "UPDATE events SET data='{\"changed\":true}' WHERE event_seq=100",
    "DELETE FROM events WHERE event_seq=100",
    "UPDATE events SET api_version=1,event_seq=NULL,boot_id=NULL,boot_seq=NULL,uptime_ms=NULL WHERE event_seq=100",
])
def test_e77a_event_immutable(sequence_conn, statement):
    conn = sequence_conn
    _accept(conn, 100)
    before = conn.execute("SELECT * FROM events").fetchall()
    with pytest.raises(sqlite3.IntegrityError), conn:
        conn.execute(statement)
    assert conn.execute("SELECT * FROM events").fetchall() == before


@pytest.mark.parametrize("recursive", [0, 1])
def test_e77a_event_replace(sequence_conn, recursive):
    conn = sequence_conn
    _accept(conn, 100)
    conn.execute(f"PRAGMA recursive_triggers={recursive}")
    with pytest.raises(sqlite3.IntegrityError), conn:
        conn.execute("INSERT OR REPLACE INTO events SELECT * FROM events WHERE event_seq=100")
    assert conn.execute("SELECT COUNT(*) FROM events WHERE event_seq=100").fetchone() == (1,)


@pytest.mark.parametrize("status", ["PARTIAL", "RECOVERED"])
def test_e77a_false_progress(sequence_conn, status):
    conn = sequence_conn
    _accept(conn, 100)
    _accept(conn, 104)
    with pytest.raises(sqlite3.IntegrityError), conn:
        conn.execute(
            "UPDATE event_sequence_gaps SET status=?, closed_at=?",
            (status, NOW.isoformat() if status == "RECOVERED" else None),
        )
    assert conn.execute("SELECT status FROM event_sequence_gaps").fetchone() == ("OPEN",)


@pytest.mark.parametrize("statement", [
    "UPDATE event_sequence_gaps SET closed_by='other'",
    "UPDATE event_sequence_gaps SET resolution_note='changed'",
    "UPDATE event_sequence_gaps SET closed_at='2026-12-07T08:00:00Z'",
    "UPDATE event_sequence_gaps SET status='OPEN',closed_at=NULL,closed_by=NULL,resolution_note=NULL",
])
def test_e77a_closed_gap_immutable(sequence_conn, statement):
    conn = sequence_conn
    _accept(conn, 100)
    _accept(conn, 102)
    with conn, closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        resolve_gap(cur, list_gaps(cur, "MTA-001")[0].gap_id,
                    closed_by="engineer", resolution_note="Checked", now=NOW)
    before = conn.execute("SELECT * FROM event_sequence_gaps").fetchall()
    with pytest.raises(sqlite3.IntegrityError), conn:
        conn.execute(statement)
    _accept(conn, 101)
    assert conn.execute("SELECT * FROM event_sequence_gaps").fetchall() == before


@pytest.mark.parametrize(("previous", "number", "wrong_kind"), [
    (None, 100, SequenceKind.NEXT),
    (100, 101, SequenceKind.FIRST),
    (100, 105, SequenceKind.NEXT),
    (100, 98, SequenceKind.GAP),
])
def test_e77b_invalid_plan(sequence_conn, previous, number, wrong_kind):
    conn = sequence_conn
    if previous is not None:
        _accept(conn, previous)
    before = conn.execute("SELECT * FROM events").fetchall()
    with pytest.raises(ValueError, match="Invalid sequence plan"), conn, closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        meta = _metadata(number)
        plan = plan_sequence(cur, "MTA-001", meta)
        event_id = _insert(cur, "MTA-001", meta)
        record_sequence(cur, replace(plan, kind=wrong_kind), event_id, NOW)
    assert conn.execute("SELECT * FROM events").fetchall() == before
    assert conn.execute("SELECT COUNT(*) FROM event_sequence_gaps").fetchone() == (0,)
    _accept(conn, number)


def test_e77b_unexpected_existing_id(sequence_conn):
    conn = sequence_conn
    with pytest.raises(ValueError, match="Invalid sequence plan"), conn, closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        meta = _metadata(100)
        plan = plan_sequence(cur, "MTA-001", meta)
        event_id = _insert(cur, "MTA-001", meta)
        record_sequence(cur, replace(plan, existing_event_id=event_id), event_id, NOW)
    assert conn.execute("SELECT COUNT(*) FROM events WHERE api_version=2").fetchone() == (0,)


@pytest.mark.parametrize("offset", [-300, 0, 300])
def test_e77b_recovery_clock(sequence_conn, offset):
    conn = sequence_conn
    _accept(conn, 100)
    _accept(conn, 102)
    now = NOW + timedelta(seconds=offset)
    with conn, closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        meta = _metadata(101)
        plan = plan_sequence(cur, "MTA-001", meta)
        record_sequence(cur, plan, _insert(cur, "MTA-001", meta), now)
    with closing(conn.cursor()) as cur:
        gap = list_gaps(cur, "MTA-001")[0]
        assert gap.status == "RECOVERED" and gap.remaining_count == 0
        assert gap.closed_at is not None
        assert datetime.fromisoformat(gap.closed_at) == max(NOW, now)


@pytest.mark.parametrize("number", [100, 102])
def test_e77b_session_priority(sequence_registry, number):
    conn = sequence_registry
    source_id = "MTA-001-E0000000101"
    data = {"product_id": "COLA", "price": 150, "payment": "SUCCESS", "dispense": "SUCCESS"}
    with conn, closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        meta = _metadata(101)
        plan = plan_sequence(cur, "MTA-001", meta)
        cur.execute(
            "INSERT INTO events (event_id, device_id, event_type, session_id, created_at, data, "
            "api_version, event_seq, boot_id, boot_seq, uptime_ms) "
            "VALUES (?, 'MTA-001', 'SALE', 'S101', ?, ?, 2, 101, ?, 1, 0)",
            (source_id, NOW.isoformat(), canonical_json(data), meta.boot_id),
        )
        cur.execute(
            "INSERT INTO sales (event_id, device_id, session_id, product_id, price, payment, dispense, sold_at) "
            "VALUES (?, 'MTA-001', 'S101', 'COLA', 150, 'SUCCESS', 'SUCCESS', ?)",
            (source_id, NOW.isoformat()),
        )
        record_sequence(cur, plan, source_id, NOW)
    original = canonical_v2(source_id, "MTA-001", "SALE", "S101", NOW, data, _metadata(101))
    incoming_id = "OTHER-ID" if number == 100 else _metadata(number).event_id("MTA-001")
    incoming = canonical_v2(incoming_id, "MTA-001", "SALE", "S101", NOW, data, _metadata(number))
    tables = ("events", "sales", "inventory", "event_sequence_gaps")
    before = [conn.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall() for table in tables]
    if number == 100:
        with pytest.raises(ValueError, match="classification"):
            conflicts.register_conflict("SESSION_CONFLICT", original, incoming)
        assert conn.execute("SELECT COUNT(*) FROM event_conflicts").fetchone() == (0,)
        assert conn.execute("SELECT COUNT(*) FROM event_conflict_history").fetchone() == (0,)
    else:
        assert conflicts.register_conflict("SESSION_CONFLICT", original, incoming) > 0
        assert conn.execute("SELECT conflict_type FROM event_conflicts").fetchone() == ("SESSION_CONFLICT",)
    assert [conn.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall() for table in tables] == before


@pytest.fixture
def e84_registry(sequence_conn, monkeypatch, tmp_path):
    conn = sequence_conn
    path = tmp_path / "time-registry.db"
    with closing(sqlite3.connect(path)) as target:
        conn.backup(target)
    assert migrate_to_seven(path, tmp_path / "before7.db") == [7]
    monkeypatch.setenv("MTA_DB_PATH", str(path))
    with closing(sqlite3.connect(path)) as target:
        target.execute("PRAGMA foreign_keys = ON")
        yield target


@pytest.mark.parametrize(("original", "incoming", "event_id", "expected"), [
    (None, None, "MTA-001-E0000000100", EventDecision.IDENTICAL),
    (None, NOW, "MTA-001-E0000000100", EventDecision.EVENT_ID_CONFLICT),
    (NOW, None, "MTA-001-E0000000100", EventDecision.EVENT_ID_CONFLICT),
    (None, None, "OTHER-ID", EventDecision.EVENT_SEQUENCE_CONFLICT),
])
def test_e84_registry_time(e84_registry, original, incoming, event_id, expected):
    from mta_project.time_utils import format_calendar_time

    conn = e84_registry
    meta = _metadata(100)
    occurrence = None if original is None else format_calendar_time(original)
    with conn:
        conn.execute(
            "INSERT INTO events (event_id,device_id,event_type,created_at,data,api_version,"
            "event_seq,boot_id,boot_seq,uptime_ms,device_time,received_at) "
            "VALUES (?,?,?,?,?,2,?,?,?,?,?,?)",
            (meta.event_id("MTA-001"), "MTA-001", "LOAD", occurrence, "{}",
             meta.event_seq, meta.boot_id, meta.boot_seq, meta.uptime_ms, occurrence,
             "2026-12-06T12:00:00.000000Z"),
        )
    before = conn.execute("SELECT * FROM events ORDER BY event_id").fetchall()
    with conn, closing(conn.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        result = classify_v2(cur, event_id, "MTA-001", "LOAD", None, incoming, {}, meta)
        assert result.decision == expected
    if expected == EventDecision.IDENTICAL:
        assert conn.execute("SELECT COUNT(*) FROM event_conflicts").fetchone() == (0,)
    else:
        first = conflicts.register_classified_conflict(result)
        assert conflicts.register_classified_conflict(result) == first
        row = conn.execute(
            "SELECT original_payload,incoming_payload,occurrence_count FROM event_conflicts"
        ).fetchone()
        assert parse_json(row[0])["created_at"] == occurrence
        assert parse_json(row[1])["created_at"] == (
            None if incoming is None else format_calendar_time(incoming)
        )
        assert row[2] == 2
    assert conn.execute("SELECT * FROM events ORDER BY event_id").fetchall() == before


def test_e84_new_unknown_event(e84_registry):
    with e84_registry, closing(e84_registry.cursor()) as cur:
        cur.execute("BEGIN IMMEDIATE")
        meta = _metadata(100)
        result = classify_v2(cur, meta.event_id("MTA-001"), "MTA-001", "LOAD", None, None, {}, meta)
        assert result.decision == EventDecision.NEW
        assert result.plan is not None
        assert result.plan.kind == SequenceKind.FIRST
        assert parse_json(result.incoming)["created_at"] is None
