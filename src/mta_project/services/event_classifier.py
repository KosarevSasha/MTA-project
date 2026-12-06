"""Read-only classification of known-time v2 events inside a caller transaction."""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from mta_project.services.event_normalizer import (
    canonical_stored_v1,
    canonical_stored_v2,
    canonical_v2,
)
from mta_project.services.event_sequence import (
    SequenceKind,
    SequenceMetadata,
    SequencePlan,
    plan_sequence,
)


class EventDecision(StrEnum):
    NEW = "NEW"
    IDENTICAL = "IDENTICAL"
    EVENT_ID_CONFLICT = "EVENT_ID_CONFLICT"
    EVENT_SEQUENCE_CONFLICT = "EVENT_SEQUENCE_CONFLICT"
    INVALID_ID = "INVALID_ID"
    UNCOMPARABLE = "UNCOMPARABLE"


@dataclass(frozen=True)
class EventClassification:
    decision: EventDecision
    incoming: str
    original: str | None = None
    plan: SequencePlan | None = None


def _original(row: sqlite3.Row) -> str:
    version = row["api_version"]
    if type(version) is not int or version not in (1, 2):
        raise ValueError("Invalid stored protocol version")
    if version == 1:
        if any(row[key] is not None for key in ("event_seq", "boot_id", "boot_seq", "uptime_ms")):
            raise ValueError("Invalid legacy metadata")
        return canonical_stored_v1(row)
    return canonical_stored_v2(row)


def classify_v2(
    cur: sqlite3.Cursor, event_id: str, device_id: str, event_type: str,
    session_id: str | None, created_at: datetime, data: dict, metadata: SequenceMetadata,
) -> EventClassification:
    """Caller authenticates and validates the envelope, owns BEGIN IMMEDIATE.

    NEW is only a candidate for business validation, not acceptance.
    No result authorizes ACK or conflict persistence by itself.
    """
    if not cur.connection.in_transaction:
        raise RuntimeError("Classification requires caller transaction")
    incoming = canonical_v2(event_id, device_id, event_type, session_id, created_at, data, metadata)
    # A dedicated cursor avoids depending on or altering the caller's row factory.
    with closing(cur.connection.cursor()) as reader:
        reader.row_factory = sqlite3.Row
        row = reader.execute("SELECT * FROM events WHERE event_id=?", (event_id,)).fetchone()
        if row is not None:
            try:
                original = _original(row)
            except (ValueError, TypeError, OverflowError, RecursionError, IndexError, KeyError):
                return EventClassification(EventDecision.UNCOMPARABLE, incoming)
            decision = EventDecision.IDENTICAL if incoming == original else EventDecision.EVENT_ID_CONFLICT
            return EventClassification(decision, incoming, original)
        plan = plan_sequence(reader, device_id, metadata)
        if plan.kind == SequenceKind.OCCUPIED:
            row = reader.execute(
                "SELECT * FROM events WHERE event_id=?", (plan.existing_event_id,),
            ).fetchone()
            try:
                if row is None or row["api_version"] != 2:
                    raise ValueError("Invalid sequence owner")
                original = _original(row)
            except (ValueError, TypeError, OverflowError, RecursionError, IndexError, KeyError):
                return EventClassification(EventDecision.UNCOMPARABLE, incoming)
            return EventClassification(EventDecision.EVENT_SEQUENCE_CONFLICT, incoming, original)
        if event_id != metadata.event_id(device_id):
            return EventClassification(EventDecision.INVALID_ID, incoming)
        return EventClassification(EventDecision.NEW, incoming, plan=plan)
