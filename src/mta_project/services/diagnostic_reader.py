"""DS-03 read-only diagnostic history and bounded exports."""

import json
from datetime import UTC, datetime

from mta_project.storage.diagnostic import DiagnosticStore

STALE_SECONDS = 10
PAGE_MAX = 500


class BootNotFound(LookupError):
    """No recorded boot for the requested device."""


def _boot(conn, device_id, boot_id):
    row = conn.execute(
        "SELECT * FROM diag_boots WHERE device_id=? AND boot_id=?",
        (device_id, boot_id),
    ).fetchone()
    if row is None:
        raise BootNotFound
    return dict(row)


def _snapshot(conn, device_id, boot_id):
    row = conn.execute(
        "SELECT * FROM diag_snapshots WHERE device_id=? AND boot_id=?",
        (device_id, boot_id),
    ).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["data"] = json.loads(result.pop("data_json"))
    age = (datetime.now(UTC) - datetime.fromisoformat(result["received_at"])).total_seconds()
    result["receipt_age_seconds"] = max(0, age)
    result["receipt_freshness"] = (
        "clock_uncertain" if age < 0 else "stale" if age > STALE_SECONDS else "recent"
    )
    return result


def _coverage(conn, device_id, boot_id):
    row = conn.execute(
        "SELECT count(*), min(diag_seq), max(diag_seq) FROM diag_events "
        "WHERE device_id=? AND boot_id=?", (device_id, boot_id),
    ).fetchone()
    count, first, last = row
    return {
        "stored_count": count,
        "first_sequence": first,
        "last_sequence": last,
        "missing_through_last": 0 if last is None else last - count,
    }


def _events(conn, device_id, boot_id, *, after, through, limit, source, level):
    # Only fixed SQL fragments; all external values bound as parameters.
    query = "SELECT * FROM diag_events WHERE device_id=? AND boot_id=? AND diag_seq>? AND diag_seq<=?"
    args = [device_id, boot_id, after, through]
    if source is not None:
        query += " AND source=?"
        args.append(source)
    if level is not None:
        query += " AND level=?"
        args.append(level)
    query += " ORDER BY diag_seq LIMIT ?"
    args.append(limit + 1)
    rows = conn.execute(query, args).fetchall()
    result = []
    for row in rows[:limit]:
        event = dict(row)
        event["data"] = json.loads(event.pop("data_json"))
        result.append(event)
    return {
        "events": result,
        "has_more": len(rows) > limit,
        "next_after_seq": result[-1]["diag_seq"] if len(rows) > limit else None,
        "through_seq": through,
        "after_seq": after,
        "source": source,
        "level": level,
    }


class DiagnosticReader:
    def __init__(self, store: DiagnosticStore):
        self.store = store

    def boots(self, device_id, *, limit=100, offset=0):
        with self.store.read_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM diag_boots WHERE device_id=? "
                "ORDER BY first_received_at DESC, boot_id DESC LIMIT ? OFFSET ?",
                (device_id, limit + 1, offset),
            ).fetchall()
            return {
                "device_id": device_id,
                "boots": [dict(row) for row in rows[:limit]],
                "next_offset": offset + limit if len(rows) > limit else None,
                "order": "first_receipt_desc",
                "active_boot_confirmed": False,
            }

    def snapshot(self, device_id, boot_id=None):
        with self.store.read_connection() as conn:
            if boot_id is None:
                row = conn.execute(
                    "SELECT boot_id FROM diag_boots WHERE device_id=? "
                    "ORDER BY first_received_at DESC, boot_id DESC LIMIT 1",
                    (device_id,),
                ).fetchone()
                if row is None:
                    raise BootNotFound
                boot_id = row[0]
                selection = "latest_first_observed"
            else:
                selection = "explicit"
            boot = _boot(conn, device_id, boot_id)
            return {
                "device_id": device_id,
                "boot": boot,
                "snapshot": _snapshot(conn, device_id, boot_id),
                "coverage": _coverage(conn, device_id, boot_id),
                "selection": selection,
                "active_boot_confirmed": False,
            }

    def journal(self, device_id, boot_id, *, after=0, through=None,
                limit=100, source=None, level=None):
        with self.store.read_connection() as conn:
            boot = _boot(conn, device_id, boot_id)
            coverage = _coverage(conn, device_id, boot_id)
            ceiling = coverage["last_sequence"] or 0
            bound = ceiling if through is None else min(through, ceiling)
            return {
                "device_id": device_id,
                "boot": boot,
                "coverage": coverage,
                **_events(conn, device_id, boot_id, after=after, through=bound,
                          limit=limit, source=source, level=level),
            }

    def export(self, device_id, boot_id, *, after=0, through=None,
               limit=PAGE_MAX, source=None, level=None):
        with self.store.read_connection() as conn:
            boot = _boot(conn, device_id, boot_id)
            coverage = _coverage(conn, device_id, boot_id)
            ceiling = coverage["last_sequence"] or 0
            bound = ceiling if through is None else min(through, ceiling)
            page = _events(conn, device_id, boot_id, after=after, through=bound,
                           limit=limit, source=source, level=level)
            return {
                "export_version": 1,
                "exported_at": datetime.now(UTC).isoformat(),
                "device_id": device_id,
                "boot": boot,
                "snapshot": _snapshot(conn, device_id, boot_id),
                "coverage": coverage,
                "active_boot_confirmed": False,
                **page,
            }
