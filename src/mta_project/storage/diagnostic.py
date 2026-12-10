"""DS-01: isolated diagnostic persistence. No operational database writes."""
import json
import os
import shutil
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

APP_ID = 0x4D544144
SCHEMA_VERSION = 1
DEFAULT_LIMIT = 100_000_000
MAX_JSON = 16_384

SCHEMA = (
    """CREATE TABLE diag_boots (
        device_id TEXT NOT NULL, boot_id TEXT NOT NULL,
        firmware_version TEXT NOT NULL, reset_reason TEXT,
        first_received_at TEXT NOT NULL, last_received_at TEXT NOT NULL,
        dropped_events INTEGER NOT NULL CHECK(dropped_events >= 0),
        PRIMARY KEY(device_id, boot_id)
    ) WITHOUT ROWID""",
    """CREATE TABLE diag_snapshots (
        device_id TEXT NOT NULL, boot_id TEXT NOT NULL,
        uptime_ms INTEGER NOT NULL CHECK(uptime_ms >= 0),
        received_at TEXT NOT NULL, data_json TEXT NOT NULL CHECK(json_valid(data_json)),
        PRIMARY KEY(device_id, boot_id),
        FOREIGN KEY(device_id, boot_id) REFERENCES diag_boots(device_id, boot_id)
    ) WITHOUT ROWID""",
    """CREATE TABLE diag_events (
        device_id TEXT NOT NULL, boot_id TEXT NOT NULL,
        diag_seq INTEGER NOT NULL CHECK(diag_seq > 0),
        uptime_ms INTEGER NOT NULL CHECK(uptime_ms >= 0),
        occurred_at TEXT, received_at TEXT NOT NULL,
        source TEXT NOT NULL, level TEXT NOT NULL, event_code TEXT NOT NULL,
        data_json TEXT NOT NULL CHECK(json_valid(data_json)),
        PRIMARY KEY(device_id, boot_id, diag_seq),
        FOREIGN KEY(device_id, boot_id) REFERENCES diag_boots(device_id, boot_id)
    ) WITHOUT ROWID""",
)


class DiagnosticStorageError(RuntimeError):
    """Storage unavailable, full or unsafe; no successful ACK."""


class DiagnosticConflict(DiagnosticStorageError):
    """Existing immutable diagnostic identity has different content."""


@dataclass(frozen=True)
class DiagnosticEvent:
    diag_seq: int
    uptime_ms: int
    occurred_at: str | None
    source: str
    level: str
    event_code: str
    data: dict


@dataclass(frozen=True)
class DiagnosticSnapshot:
    uptime_ms: int
    data: dict


@dataclass(frozen=True)
class DiagnosticBatch:
    device_id: str
    boot_id: str
    firmware_version: str
    reset_reason: str | None
    dropped_events: int
    snapshot: DiagnosticSnapshot | None
    events: tuple[DiagnosticEvent, ...]


@dataclass(frozen=True)
class PersistedBatch:
    accepted_sequences: tuple[int, ...]
    inserted: int
    duplicates: int
    snapshot_status: str


def _json(data: dict) -> str:
    if not isinstance(data, dict):
        raise TypeError("Diagnostic data must be an object")
    result = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
    if len(result.encode("utf-8")) > MAX_JSON:
        raise ValueError("Diagnostic object too large")
    return result


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _identity(path: Path) -> tuple[int, int]:
    st = path.stat()
    if not path.is_file() or not st.st_ino:
        raise DiagnosticStorageError("Diagnostic file identity unavailable")
    return st.st_dev, st.st_ino


class DiagnosticStore:
    """Explicit provision, then existing-file-only transactions.

    Single trusted DEV/TEST process; not a hostile filesystem security boundary.
    HTTP-level typed field allowlists and wire limits belong to DS-02.
    """

    def __init__(self, path: Path, operational_path: Path, *, limit: int = DEFAULT_LIMIT):
        if not path.is_absolute() or not operational_path.is_absolute():
            raise DiagnosticStorageError("Absolute database paths required")
        if type(limit) is not int or limit < 65_536:
            raise DiagnosticStorageError("Invalid diagnostic storage limit")
        self.path = path.resolve()
        self.operational_path = operational_path.resolve()
        self.limit = limit
        self._file_id: tuple[int, int] | None = None
        self._check_separation()

    def _check_separation(self):
        # Include both main files and every reserved sidecar. Resolve each
        # independently, including dangling symlinks, and compare existing
        # file identities to catch hardlinks. Never open SQLite on collision.
        op = self.operational_path.resolve()
        diag = self.path.resolve()
        suffixes = ("-wal", "-shm", "-journal")
        operational = [op, *(op.with_name(op.name + s) for s in (*suffixes, ".maintenance.lock"))]
        diagnostic = [diag, *(diag.with_name(diag.name + s) for s in suffixes)]
        try:
            for candidate in diagnostic:
                resolved = candidate.resolve()
                for other in operational:
                    if resolved == other.resolve():
                        raise DiagnosticStorageError("Diagnostic path overlaps operational storage")
                    try:
                        aliases = os.path.samefile(candidate, other)
                    except FileNotFoundError:
                        aliases = False
                    if aliases:
                        raise DiagnosticStorageError("Diagnostic file aliases operational storage")
        except (OSError, RuntimeError) as exc:
            if isinstance(exc, DiagnosticStorageError):
                raise
            raise DiagnosticStorageError("Unable to verify storage separation") from exc

    def _verify_identity(self):
        self._check_separation()
        if self._file_id is None or _identity(self.path) != self._file_id:
            raise DiagnosticStorageError("Diagnostic file replaced or not provisioned")

    @staticmethod
    def _verify_schema(conn: sqlite3.Connection):
        if (conn.execute("PRAGMA application_id").fetchone()[0] != APP_ID
                or conn.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION):
            raise DiagnosticStorageError("Unknown diagnostic schema")
        actual = conn.execute(
            "SELECT sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        if sorted(row[0] or "" for row in actual) != sorted(SCHEMA):
            raise DiagnosticStorageError("Unexpected diagnostic schema")
        if conn.execute("PRAGMA journal_mode").fetchone()[0].lower() != "delete":
            raise DiagnosticStorageError("Unexpected diagnostic journal mode")

    def provision(self):
        """Create only an absent dedicated file, or validate existing schema."""
        self._check_separation()
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            self._file_id = _identity(self.path)
            with self._connection():
                pass
            return
        os.close(fd)
        self._file_id = _identity(self.path)
        self._verify_identity()
        # Never delete a partially initialized file automatically after failure.
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=1)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                for statement in SCHEMA:
                    conn.execute(statement)
                conn.execute(f"PRAGMA application_id={APP_ID}")
                conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                self._verify_identity()
            self._verify_schema(conn)

    @contextmanager
    def _connection(self):
        self._verify_identity()
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=1)) as conn:
            self._verify_identity()
            conn.execute("PRAGMA foreign_keys=ON")
            self._verify_schema(conn)
            yield conn

    def _capacity(self, conn: sqlite3.Connection):
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
        pages = conn.execute("PRAGMA page_count").fetchone()[0]
        ceiling = self.limit // page_size
        if pages >= ceiling or shutil.disk_usage(self.path.parent).free < self.limit:
            raise DiagnosticStorageError("Diagnostic storage capacity exhausted")
        conn.execute(f"PRAGMA max_page_count={ceiling}")
        # Main-file ceiling; rollback journal has separate transient disk usage.

    def persist(self, batch: DiagnosticBatch) -> PersistedBatch:
        """Atomically persist one validated batch; return only after commit."""
        if len(batch.events) > 16:
            raise ValueError("Too many diagnostic events")
        if type(batch.dropped_events) is not int or not 0 <= batch.dropped_events < 2**63:
            raise ValueError("Invalid dropped count")
        ids = tuple(e.diag_seq for e in batch.events)
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate sequence within batch")
        for event in batch.events:
            if (type(event.diag_seq) is not int or not 0 < event.diag_seq < 2**63
                    or type(event.uptime_ms) is not int or not 0 <= event.uptime_ms < 2**63):
                raise ValueError("Invalid diagnostic sequence or uptime")
        if batch.snapshot is not None and (type(batch.snapshot.uptime_ms) is not int
                or not 0 <= batch.snapshot.uptime_ms < 2**63):
            raise ValueError("Invalid snapshot uptime")
        encoded = [_json(e.data) for e in batch.events]
        snapshot_json = _json(batch.snapshot.data) if batch.snapshot is not None else None
        key = (batch.device_id, batch.boot_id)
        now = _now()
        inserted = duplicates = 0
        snapshot_status = "absent"
        with self._connection() as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            self._capacity(conn)
            boot = conn.execute(
                "SELECT firmware_version,reset_reason FROM diag_boots WHERE device_id=? AND boot_id=?", key
            ).fetchone()
            if boot is not None and (boot[0] != batch.firmware_version or
                    (boot[1] is not None and batch.reset_reason is not None and boot[1] != batch.reset_reason)):
                raise DiagnosticConflict("Boot metadata differs")
            conn.execute(
                "INSERT INTO diag_boots VALUES (?,?,?,?,?,?,?) "
                "ON CONFLICT(device_id,boot_id) DO UPDATE SET "
                "last_received_at=max(last_received_at,excluded.last_received_at), "
                "reset_reason=coalesce(reset_reason,excluded.reset_reason), "
                "dropped_events=max(dropped_events,excluded.dropped_events)",
                (*key, batch.firmware_version, batch.reset_reason, now, now, batch.dropped_events),
            )
            for event, data in zip(batch.events, encoded, strict=True):
                values = (event.uptime_ms, event.occurred_at, event.source, event.level, event.event_code, data)
                previous = conn.execute(
                    "SELECT uptime_ms,occurred_at,source,level,event_code,data_json FROM diag_events "
                    "WHERE device_id=? AND boot_id=? AND diag_seq=?", (*key, event.diag_seq),
                ).fetchone()
                if previous is not None:
                    if previous != values:
                        raise DiagnosticConflict("Diagnostic event identity differs")
                    duplicates += 1
                    continue
                conn.execute(
                    "INSERT INTO diag_events VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (*key, event.diag_seq, event.uptime_ms, event.occurred_at, now,
                     event.source, event.level, event.event_code, data),
                )
                inserted += 1
            if batch.snapshot is not None:
                uptime = batch.snapshot.uptime_ms
                old = conn.execute(
                    "SELECT uptime_ms,data_json FROM diag_snapshots WHERE device_id=? AND boot_id=?", key
                ).fetchone()
                if old is not None and uptime == old[0]:
                    if old[1] != snapshot_json:
                        raise DiagnosticConflict("Snapshot identity differs")
                    snapshot_status = "duplicate"
                elif old is not None and uptime < old[0]:
                    snapshot_status = "stale"
                else:
                    conn.execute(
                        "INSERT INTO diag_snapshots VALUES (?,?,?,?,?) "
                        "ON CONFLICT(device_id,boot_id) DO UPDATE SET "
                        "uptime_ms=excluded.uptime_ms,received_at=excluded.received_at,data_json=excluded.data_json",
                        (*key, uptime, now, snapshot_json),
                    )
                    snapshot_status = "stored"
            self._verify_identity()
        return PersistedBatch(ids, inserted, duplicates, snapshot_status)

    @contextmanager
    def read_connection(self):
        """One consistent read-only diagnostic transaction; never create a file."""
        self._verify_identity()
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=1)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only=ON")
            with conn:
                conn.execute("BEGIN")
                self._verify_identity()
                self._verify_schema(conn)
                yield conn
                self._verify_identity()
        self._verify_identity()
