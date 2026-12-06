"""Sequence planning on disposable, explicitly migrated schema 5 databases."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime

import pytest

from mta_project.maintenance.migrations import (
    BASELINE_FILES,
    ROOT,
    apply_baseline,
    apply_pending,
)
from mta_project.services.event_sequence import (
    MAX_EVENT_SEQUENCE,
    MAX_SAFE_INTEGER,
    SequenceKind,
    SequenceMetadata,
    plan_sequence,
    record_sequence,
)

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
    apply_pending(path, tmp_path / "before.db")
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
    ).fetchall() == [(3, MAX_EVENT_SEQUENCE - 1, "OPEN")]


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
