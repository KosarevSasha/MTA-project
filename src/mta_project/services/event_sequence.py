"""Transport-independent sequence planning and gap registration (E7.3–E7.4)."""

import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from mta_project.time_utils import to_db_time

MAX_EVENT_SEQUENCE = 9_999_999_999
MAX_SAFE_INTEGER = 2**53 - 1


class SequenceKind(StrEnum):
    FIRST = "FIRST"
    NEXT = "NEXT"
    GAP = "GAP"
    LATE = "LATE"
    OCCUPIED = "OCCUPIED"


@dataclass(frozen=True)
class SequenceMetadata:
    event_seq: int
    boot_id: str
    boot_seq: int
    uptime_ms: int

    def __post_init__(self):
        _integer(self.event_seq, 1, MAX_EVENT_SEQUENCE)
        if not isinstance(self.boot_id, str) or re.fullmatch(r"[0-9a-f]{32}", self.boot_id) is None:
            raise ValueError("Invalid boot ID")
        _integer(self.boot_seq, 1, MAX_SAFE_INTEGER)
        _integer(self.uptime_ms, 0, MAX_SAFE_INTEGER)

    def event_id(self, device_id: str) -> str:
        return f"{device_id}-E{self.event_seq:010d}"


def _integer(value: int, minimum: int, maximum: int):
    if type(value) is not int:
        raise TypeError("Sequence metadata must be integer")
    if not minimum <= value <= maximum:
        raise ValueError("Sequence metadata out of range")


@dataclass(frozen=True)
class SequencePlan:
    device_id: str
    event_seq: int
    kind: SequenceKind
    previous_max: int | None
    existing_event_id: str | None = None

    @property
    def gap(self) -> tuple[int, int] | None:
        if self.kind == SequenceKind.GAP and self.previous_max is not None:
            return self.previous_max + 1, self.event_seq - 1
        return None


def _require_transaction(cur: sqlite3.Cursor):
    if not cur.connection.in_transaction:
        raise RuntimeError("Sequence operation requires caller transaction")


def plan_sequence(cur: sqlite3.Cursor, device_id: str, metadata: SequenceMetadata) -> SequencePlan:
    """Call before inserting the event, under caller-owned BEGIN IMMEDIATE."""
    _require_transaction(cur)
    number = metadata.event_seq
    occupied = cur.execute(
        "SELECT event_id FROM events WHERE device_id=? AND event_seq=?",
        (device_id, number),
    ).fetchone()
    previous = cur.execute(
        "SELECT MAX(event_seq) FROM events WHERE device_id=? AND event_seq IS NOT NULL",
        (device_id,),
    ).fetchone()[0]
    if occupied is not None:
        return SequencePlan(device_id, number, SequenceKind.OCCUPIED, previous, occupied[0])
    return SequencePlan(device_id, number, _sequence_kind(number, previous), previous)


def _sequence_kind(number: int, previous: int | None) -> SequenceKind:
    if previous is None:
        return SequenceKind.FIRST
    if number == previous + 1:
        return SequenceKind.NEXT
    if number > previous + 1:
        return SequenceKind.GAP
    return SequenceKind.LATE


def record_sequence(cur: sqlite3.Cursor, plan: SequencePlan, event_id: str, detected_at: datetime):
    """Call after event INSERT, before commit; never commits or rolls back."""
    _require_transaction(cur)
    if plan.kind == SequenceKind.OCCUPIED:
        raise ValueError("Occupied sequence cannot be registered")
    if detected_at.tzinfo is None or detected_at.utcoffset() is None:
        raise ValueError("Detection time must include timezone")
    row = cur.execute(
        "SELECT event_id FROM events WHERE device_id=? AND event_seq=? AND api_version=2",
        (plan.device_id, plan.event_seq),
    ).fetchone()
    if row is None or row[0] != event_id:
        raise ValueError("Sequence event not inserted")
    previous = cur.execute(
        "SELECT MAX(event_seq) FROM events WHERE device_id=? AND event_seq IS NOT NULL AND event_seq<>?",
        (plan.device_id, plan.event_seq),
    ).fetchone()[0]
    if previous != plan.previous_max:
        raise ValueError("Sequence plan is stale")
    if plan.kind != _sequence_kind(plan.event_seq, previous) or plan.existing_event_id is not None:
        raise ValueError("Invalid sequence plan classification")
    if plan.gap is not None:
        cur.execute(
            "INSERT INTO event_sequence_gaps "
            "(device_id, seq_from, seq_to, detected_at, detected_by_event_id) VALUES (?, ?, ?, ?, ?)",
            (plan.device_id, *plan.gap, to_db_time(detected_at), event_id),
        )
    elif plan.kind == SequenceKind.LATE:
        _recover_gap(cur, plan.device_id, plan.event_seq, detected_at)


@dataclass(frozen=True)
class GapProgress:
    gap_id: int
    device_id: str
    seq_from: int
    seq_to: int
    detected_at: str
    detected_by_event_id: str
    status: str
    closed_at: str | None
    closed_by: str | None
    resolution_note: str | None
    recovered_count: int

    @property
    def total_count(self) -> int:
        return self.seq_to - self.seq_from + 1

    @property
    def remaining_count(self) -> int:
        return self.total_count - self.recovered_count


_GAP_QUERY = (
    "SELECT g.gap_id, g.device_id, g.seq_from, g.seq_to, g.detected_at, "
    "g.detected_by_event_id, g.status, g.closed_at, g.closed_by, g.resolution_note, "
    "(SELECT COUNT(*) FROM events e WHERE e.device_id=g.device_id "
    "AND e.event_seq BETWEEN g.seq_from AND g.seq_to) "
    "FROM event_sequence_gaps g"
)


def get_gap_progress(cur: sqlite3.Cursor, gap_id: int) -> GapProgress | None:
    row = cur.execute(_GAP_QUERY + " WHERE g.gap_id=?", (gap_id,)).fetchone()
    return GapProgress(*row) if row is not None else None


def list_gaps(
    cur: sqlite3.Cursor, device_id: str, *, limit: int = 100, offset: int = 0,
) -> list[GapProgress]:
    _integer(limit, 1, 1000)
    _integer(offset, 0, MAX_SAFE_INTEGER)
    rows = cur.execute(
        _GAP_QUERY + " WHERE g.device_id=? ORDER BY g.gap_id LIMIT ? OFFSET ?",
        (device_id, limit, offset),
    ).fetchall()
    return [GapProgress(*row) for row in rows]


def _closure_time(gap: GapProgress, now: datetime) -> str:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Closure time must include timezone")
    if now < datetime.fromisoformat(gap.detected_at):
        raise ValueError("Closure precedes detection")
    return to_db_time(now)


def _recover_gap(cur: sqlite3.Cursor, device_id: str, number: int, now: datetime):
    _require_transaction(cur)
    rows = cur.execute(
        _GAP_QUERY + " WHERE g.device_id=? AND ? BETWEEN g.seq_from AND g.seq_to",
        (device_id, number),
    ).fetchall()
    if not rows:
        return
    if len(rows) != 1:
        raise ValueError("Overlapping gap history")
    gap = GapProgress(*rows[0])
    if gap.status == "RESOLVED":
        return
    if gap.status == "RECOVERED":
        raise ValueError("Recovered gap contains a new sequence")
    if gap.remaining_count == 0:
        cur.execute(
            "UPDATE event_sequence_gaps SET status='RECOVERED', closed_at=? WHERE gap_id=?",
            (to_db_time(max(now, datetime.fromisoformat(gap.detected_at))), gap.gap_id),
        )
    else:
        cur.execute(
            "UPDATE event_sequence_gaps SET status='PARTIAL' WHERE gap_id=?", (gap.gap_id,),
        )


def resolve_gap(
    cur: sqlite3.Cursor, gap_id: int, *, closed_by: str, resolution_note: str, now: datetime,
) -> None:
    """Document engineering reconciliation; caller owns authorization and transaction."""
    _require_transaction(cur)
    if not isinstance(closed_by, str) or not isinstance(resolution_note, str):
        raise TypeError("Resolution metadata must be text")
    if not closed_by.strip() or not resolution_note.strip():
        raise ValueError("Resolution metadata is required")
    gap = get_gap_progress(cur, gap_id)
    if gap is None:
        raise ValueError("Gap not found")
    if gap.status not in ("OPEN", "PARTIAL"):
        raise ValueError("Gap already closed")
    if gap.remaining_count == 0:
        raise ValueError("Fully restored gap requires recovery")
    cur.execute(
        "UPDATE event_sequence_gaps SET status='RESOLVED', closed_at=?, closed_by=?, "
        "resolution_note=? WHERE gap_id=?",
        (_closure_time(gap, now), closed_by.strip(), resolution_note.strip(), gap_id),
    )
