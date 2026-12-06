"""Transport-independent sequence planning and gap registration (E7.3)."""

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
    if previous is None:
        kind = SequenceKind.FIRST
    elif number == previous + 1:
        kind = SequenceKind.NEXT
    elif number > previous + 1:
        kind = SequenceKind.GAP
    else:
        kind = SequenceKind.LATE
    return SequencePlan(device_id, number, kind, previous)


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
    if plan.gap is not None:
        cur.execute(
            "INSERT INTO event_sequence_gaps "
            "(device_id, seq_from, seq_to, detected_at, detected_by_event_id) VALUES (?, ?, ?, ?, ?)",
            (plan.device_id, *plan.gap, to_db_time(detected_at), event_id),
        )
