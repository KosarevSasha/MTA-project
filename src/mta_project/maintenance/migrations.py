"""Explicit operational schema baseline; no automatic migration or DB creation."""

import argparse
import hashlib
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from mta_project.maintenance.integrity import capture, differences
from mta_project.maintenance.locking import MaintenanceBusyError, maintenance_lock
from mta_project.maintenance.reporting import MigrationReport, snapshot
from mta_project.time_utils import compare_calendar_times, normalize_calendar_time

BASELINE_VERSION = 1
SERVER_VERSION = "v1.6-DIAG"
ROOT = Path(__file__).resolve().parents[3]  # Checkout helper for existing DEV tests.
RESOURCE_ROOT = Path(__file__).resolve().parent / "sql_resources"
BASELINE_FILES = ("mta_schema.sql", "mta_errors.sql")
LEDGER_SQL = """
CREATE TABLE schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    checksum TEXT NOT NULL,
    applied_at TEXT NOT NULL,
    server_version TEXT NOT NULL,
    execution_ms INTEGER NOT NULL CHECK (execution_ms >= 0)
)
"""


class MigrationError(RuntimeError):
    """Database cannot safely be baselined."""


@contextmanager
def _connect(path: Path, *, writable: bool = False):
    mode = "rw" if writable else "ro"
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode={mode}", uri=True)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        yield conn


def _scripts(root: Path):
    return [(root / name).read_bytes() for name in BASELINE_FILES]


def _checksum(scripts: list[bytes]) -> str:
    digest = hashlib.sha256()
    for script in [*scripts, LEDGER_SQL.encode("utf-8")]:
        # Git may convert line endings on Windows.
        normalized = script.replace(b"\r\n", b"\n")
        digest.update(len(normalized).to_bytes(8, "big"))
        digest.update(normalized)
    return digest.hexdigest()


def _schema(conn: sqlite3.Connection):
    rows = conn.execute(
        """
        SELECT type, name, tbl_name, sql FROM sqlite_schema
        WHERE name NOT GLOB 'sqlite_*'
        ORDER BY type, name
        """
    ).fetchall()
    # SQLite preserves SQL line endings in sqlite_schema. Normalize only
    # CRLF, not SQL tokens, constraints, or other whitespace.
    return [
        (kind, name, table, sql.replace("\r\n", "\n") if sql else sql)
        for kind, name, table, sql in rows
    ]


def _expected(scripts: list[bytes], *, registered: bool):
    with closing(sqlite3.connect(":memory:")) as conn:
        for script in scripts:
            conn.executescript(script.decode("utf-8"))
        if registered:
            conn.execute(LEDGER_SQL)
        return _schema(conn)


def _integrity(conn: sqlite3.Connection):
    if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise MigrationError("Integrity check failed")
    if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise MigrationError("Foreign key check failed")


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str
    reference_sql: str | None = None

    @property
    def rebuild(self) -> bool:
        # The directive is part of the checksummed SQL, not a runtime override.
        return self.sql.splitlines()[:1] == ["-- mta: rebuild"]

    @property
    def checksum(self) -> str:
        if self.reference_sql is None:
            return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()
        digest = hashlib.sha256(b"MTA migration pair v1\0")
        for script in (self.sql, self.reference_sql):
            data = script.encode("utf-8")
            digest.update(len(data).to_bytes(8, "big"))
            digest.update(data)
        return digest.hexdigest()


def discover(root: Path = RESOURCE_ROOT) -> list[Migration]:
    directory = root / "migrations" / "operational"
    if not directory.is_dir():
        raise MigrationError("Missing operational migration directory")
    all_files = sorted(directory.glob("*.sql"))
    files = [path for path in all_files if not path.name.endswith(".schema.sql")]
    if root.resolve() == RESOURCE_ROOT.resolve():
        manifest = directory / "manifest.txt"
        expected = manifest.read_text(encoding="utf-8").splitlines()
        if [path.name for path in all_files] != expected:
            raise MigrationError("Operational migration manifest mismatch")
    companions = {path.name for path in all_files if path.name.endswith(".schema.sql")}
    expected_companions = {path.stem + ".schema.sql" for path in files}
    if not companions.issubset(expected_companions):
        raise MigrationError("Orphan reference schema script")
    result = []
    for path in files:
        match = re.fullmatch(r"([0-9]{3})_([a-z][a-z0-9_]*)\.sql", path.name)
        if match is None:
            raise MigrationError(f"Invalid migration filename: {path.name}")
        version = int(match[1])
        if version != len(result) + BASELINE_VERSION + 1:
            raise MigrationError("Migration versions must be consecutive from 002")
        sql = path.read_text(encoding="utf-8")
        companion = path.with_suffix(".schema.sql")
        reference = companion.read_text(encoding="utf-8") if companion.is_file() else None
        if root.resolve() == RESOURCE_ROOT.resolve() and reference is None:
            raise MigrationError(f"Missing reference schema script: {companion.name}")
        result.append(Migration(version, match[2], sql, reference))
    return result


def _authorize(action, arg1, arg2, database, trigger):
    # Scripts are trusted repository assets, but cannot end the transaction,
    # alter connection settings, attach databases or write the migration ledger.
    # SQLite checks existing rows internally when ADD COLUMN has a CHECK.
    # This read-only pragma is safe; all other pragmas remain prohibited.
    if action == sqlite3.SQLITE_PRAGMA:
        if arg1 == "quick_check" and arg2 in ("events", "inventory") and database == "main":
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY
    if action in (
        sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SAVEPOINT,
        sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH,
    ):
        return sqlite3.SQLITE_DENY
    if any(
        isinstance(name, str) and name.casefold() == "schema_migrations"
        for name in (arg1, arg2)
    ):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def _execute_script(conn: sqlite3.Connection, sql: str):
    # executescript() may implicitly commit. Execute complete statements
    # individually, including statements containing quoted semicolons.
    conn.set_authorizer(_authorize)
    try:
        pending = ""
        for char in sql:
            pending += char
            if char == ";" and sqlite3.complete_statement(pending):
                conn.execute(pending)
                pending = ""
        if pending.strip():
            # SQLite accepts trailing comments; reject incomplete SQL.
            if sqlite3.complete_statement(pending + "\n;"):
                conn.execute(pending + "\n;")
            else:
                raise MigrationError("Incomplete migration SQL")
    finally:
        conn.set_authorizer(None)


@contextmanager
def _migration_transaction(conn: sqlite3.Connection, *, rebuild: bool,
                           on_commit=None):
    if conn.in_transaction:
        raise MigrationError("Migration requires a fresh transaction")
    conn.execute("PRAGMA foreign_keys = OFF" if rebuild else "PRAGMA foreign_keys = ON")
    try:
        if conn.execute("PRAGMA foreign_keys").fetchone()[0] != int(not rebuild):
            raise MigrationError("Unable to configure migration foreign keys")
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            yield
        if on_commit is not None:
            on_commit()
    finally:
        _restore_foreign_keys(conn)


def _restore_foreign_keys(conn: sqlite3.Connection):
    conn.execute("PRAGMA foreign_keys = ON")
    if conn.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
        raise MigrationError("Unable to restore foreign key enforcement")


def _version(conn: sqlite3.Connection, scripts: list[bytes],
             migrations: list[Migration] | None = None) -> int:
    registered = conn.execute(
        "SELECT 1 FROM sqlite_schema WHERE name = 'schema_migrations'"
    ).fetchone() is not None
    if not registered:
        if _schema(conn) != _expected(scripts, registered=False):
            raise MigrationError("Unrecognized operational schema; manual review required")
        return 0
    rows = conn.execute(
        "SELECT version, name, checksum FROM schema_migrations ORDER BY version"
    ).fetchall()
    available = migrations or []
    expected = [(BASELINE_VERSION, "baseline", _checksum(scripts))]
    expected.extend((m.version, m.name, m.checksum) for m in available)
    if not rows or rows != expected[:len(rows)]:
        raise MigrationError("Unsupported migration history or checksum mismatch")
    # Production migrations have independent schema-only reference scripts.
    # Custom DEV roots may still replay legacy self-contained fixtures.
    with closing(sqlite3.connect(":memory:")) as reference:
        for script in scripts:
            reference.executescript(script.decode("utf-8"))
        reference.execute(LEDGER_SQL)
        for migration in available[:len(rows) - 1]:
            with _migration_transaction(reference, rebuild=migration.rebuild):
                _execute_script(
                    reference,
                    migration.sql if migration.reference_sql is None else migration.reference_sql,
                )
                _integrity(reference)
        if _schema(conn) != _schema(reference):
            raise MigrationError("Unrecognized operational schema; manual review required")
    return len(rows)


def validate_schema(conn: sqlite3.Connection) -> int:
    """Read-only schema/ledger validation on the caller\'s existing connection."""
    return _version(conn, _scripts(RESOURCE_ROOT), discover())


def inspect(path: Path, *, root: Path = RESOURCE_ROOT) -> int:
    """Read-only baseline/schema and integrity validation."""
    scripts = _scripts(root)
    with _connect(path) as conn:
        conn.execute("BEGIN")
        version = _version(conn, scripts, discover(root))
        _integrity(conn)
        _validate_sequences(conn)
        if version >= 6:
            _validate_gap_progress(conn)
        if version >= 8:
            _validate_fault_chronology(conn)
        if version >= 9:
            _validate_stock_schema(conn)
        return version


def _backup(source: Path, destination: Path, scripts: list[bytes],
            migrations: list[Migration] | None = None, version: int = 0):
    if source.resolve() == destination.resolve():
        raise MigrationError("Backup must be a different file")
    # Exclusive creation: never overwrite an existing backup.
    with destination.open("xb"):
        pass
    try:
        with _connect(source) as src, closing(sqlite3.connect(destination)) as dst:
            src.backup(dst)
            _integrity(dst)
            if _version(dst, scripts, migrations) != version:
                raise MigrationError("Backup schema version mismatch")
            _verify_preservation(dst, capture(src))
            if _ledger(dst) != _ledger(src) or _sequences(dst) != _sequences(src):
                raise MigrationError("Backup metadata mismatch")
    except BaseException:
        destination.unlink(missing_ok=True)
        raise


def _ledger(conn: sqlite3.Connection):
    if conn.execute(
        "SELECT 1 FROM main.sqlite_schema WHERE name = 'schema_migrations'"
    ).fetchone() is None:
        return []
    return conn.execute(
        "SELECT * FROM main.schema_migrations ORDER BY version"
    ).fetchall()


def _sequences(conn: sqlite3.Connection) -> dict[str, int]:
    if conn.execute(
        "SELECT 1 FROM main.sqlite_schema WHERE name = 'sqlite_sequence'"
    ).fetchone() is None:
        return {}
    rows = conn.execute("SELECT name, seq FROM main.sqlite_sequence").fetchall()
    result = {}
    for name, seq in rows:
        if not isinstance(name, str) or type(seq) is not int or seq < 0 or name in result:
            raise MigrationError("Invalid AUTOINCREMENT sequence metadata")
        result[name] = seq
    return result


def _validate_sequences(conn: sqlite3.Connection):
    sequences = _sequences(conn)
    # The current operational contract defines these two AUTOINCREMENT keys.
    # Extend this mapping together with any future AUTOINCREMENT schema change.
    for table, key in (("sales", "sale_id"), ("device_errors", "error_id")):
        maximum = conn.execute(f"SELECT MAX({key}) FROM main.{table}").fetchone()[0]
        if maximum is not None and maximum > sequences.get(table, 0):
            raise MigrationError(f"Invalid AUTOINCREMENT high-water mark: {table}")
    if set(sequences) - {"sales", "device_errors"}:
        raise MigrationError("Unexpected AUTOINCREMENT sequence metadata")


def _validate_gap_progress(conn: sqlite3.Connection):
    """Refuse inconsistent existing history; never repair it automatically."""
    invalid = conn.execute(
        """
        SELECT 1 FROM (
            SELECT g.*, (SELECT COUNT(*) FROM events e
                WHERE e.device_id=g.device_id AND e.event_seq BETWEEN g.seq_from AND g.seq_to
            ) AS recovered FROM event_sequence_gaps g
        ) WHERE (status='OPEN' AND recovered<>0)
            OR (status='PARTIAL' AND recovered NOT BETWEEN 1 AND seq_to-seq_from)
            OR (status='RECOVERED' AND recovered<>seq_to-seq_from+1)
        LIMIT 1
        """
    ).fetchone()
    if invalid is not None:
        raise MigrationError("Gap status contradicts event history")


def _validate_fault_chronology(conn: sqlite3.Connection):
    for occurred, cleared in conn.execute(
        "SELECT occurred_at,cleared_at FROM device_errors"
    ):
        try:
            order = compare_calendar_times(occurred, cleared)
        except (ValueError, TypeError, OverflowError) as error:
            raise MigrationError("Invalid historical fault timestamp") from error
        if order == 1:
            raise MigrationError("Historical fault chronology is reversed")


def _validate_time_backfill(conn: sqlite3.Connection):
    checks = (
        "SELECT 1 FROM events WHERE device_time IS NOT created_at OR received_at IS NOT NULL",
        "SELECT 1 FROM sales WHERE received_at IS NOT NULL",
        "SELECT 1 FROM inventory WHERE updated_at IS NOT NULL",
        (
            "SELECT 1 FROM device_errors WHERE status IS NOT CASE WHEN clear_event_id IS NULL "
            "THEN 'ACTIVE' ELSE 'CLEARED' END"
        ),
    )
    for query in checks:
        if conn.execute(query + " LIMIT 1").fetchone() is not None:
            raise MigrationError("Invalid historical time backfill")


def _validate_inventory_quantities(conn: sqlite3.Connection):
    if conn.execute(
        "SELECT 1 FROM inventory WHERE typeof(quantity) != 'integer' OR quantity < 0 LIMIT 1"
    ).fetchone() is not None:
        raise MigrationError("Invalid historical inventory quantity")


def _validate_stock_schema(conn: sqlite3.Connection):
    _validate_inventory_quantities(conn)
    if conn.execute(
        "SELECT 1 FROM inventory WHERE typeof(revision) != 'integer' OR revision < 0 LIMIT 1"
    ).fetchone() is not None:
        raise MigrationError("Invalid inventory revision")
    if conn.execute(
        "SELECT 1 FROM stock_corrections c WHERE "
        "(c.related_conflict_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM event_conflicts f "
        "WHERE f.conflict_id=c.related_conflict_id AND f.device_id=c.device_id)) OR "
        "(c.related_gap_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM event_sequence_gaps g "
        "WHERE g.gap_id=c.related_gap_id AND g.device_id=c.device_id)) LIMIT 1"
    ).fetchone() is not None:
        raise MigrationError("Invalid stock correction reference")
    for applied_at, reason, operator in conn.execute(
        "SELECT applied_at,reason,operator_id FROM stock_corrections"
    ):
        try:
            if normalize_calendar_time(applied_at) != applied_at or not reason.strip() or not operator.strip():
                raise ValueError("Invalid correction metadata")
        except (ValueError, TypeError, OverflowError, AttributeError) as error:
            raise MigrationError("Invalid stock correction metadata") from error


def _validate_stock_backfill(conn: sqlite3.Connection):
    _validate_stock_schema(conn)
    if conn.execute("SELECT 1 FROM inventory WHERE revision != 0 LIMIT 1").fetchone() is not None:
        raise MigrationError("Invalid inventory revision backfill")
    if conn.execute("SELECT 1 FROM stock_corrections LIMIT 1").fetchone() is not None:
        raise MigrationError("Stock correction history must start empty")


def _verify_sequences(conn: sqlite3.Connection, before: dict[str, int]):
    after = _sequences(conn)
    for name, value in before.items():
        if after.get(name, -1) < value:
            raise MigrationError(f"AUTOINCREMENT sequence reduced: {name}")


def _verify_preservation(conn: sqlite3.Connection, before):
    changed = differences(conn, before)
    if changed:
        raise MigrationError("Data preservation failed: " + "; ".join(changed))


def _begin_report_step(report: MigrationReport | None, conn: sqlite3.Connection,
                       version: int, target: int):
    if report is None:
        return None
    step = {
        "from_version": version, "to_version": target, "outcome": "IN_PROGRESS",
        "before": snapshot(conn, _sequences(conn)), "after": None,
    }
    report.steps.append(step)
    return step


def _finish_report_step(step, conn: sqlite3.Connection):
    if step is not None:
        step["after"] = snapshot(conn, _sequences(conn))
        step["checks"] = {
            "schema": "OK", "integrity": "OK", "foreign_keys": "OK",
            "historical_data": "OK", "ledger": "OK", "autoincrement": "OK",
        }


@contextmanager
def _report_operation(report: MigrationReport | None):
    try:
        yield
    except BaseException as error:
        if report is not None:
            report.error = f"{type(error).__name__}: {error}"
            # A failure outside a transaction or during commit must not be
            # described as a proven rollback without a fresh verification.
            report.outcome = "FAILED"
            for step in report.steps:
                if step["outcome"] == "IN_PROGRESS":
                    step["outcome"] = "NOT_CONFIRMED"
                    step["after"] = None
                    step.pop("checks", None)
        raise
    else:
        if report is not None:
            report.outcome = "COMMIT" if report.steps else "NO_CHANGES"


def apply_baseline(path: Path, backup: Path, *, root: Path = RESOURCE_ROOT,
                   report: MigrationReport | None = None) -> bool:
    with _report_operation(report), maintenance_lock(path):
        return _apply_baseline(path, backup, root=root, report=report)


def _apply_baseline(path: Path, backup: Path, *, root: Path,
                    report: MigrationReport | None) -> bool:
    """Register version 1 only; caller must stop application writers first."""
    scripts = _scripts(root)
    discover(root)
    started = time.monotonic()
    with _connect(path, writable=True) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        version = _version(conn, scripts)
        _integrity(conn)
        _validate_sequences(conn)
        if version == BASELINE_VERSION:
            return False
        # The reserved write lock prevents another writer changing the source
        # between validation, backup and registration. Backup uses a reader.
        before = capture(conn)
        step = _begin_report_step(report, conn, version, BASELINE_VERSION)
        _backup(path, backup, scripts)
        if report is not None:
            report.backup_verified = True
        conn.execute(LEDGER_SQL)
        conn.execute(
            """
            INSERT INTO schema_migrations
                (version, name, checksum, applied_at, server_version, execution_ms)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                BASELINE_VERSION,
                "baseline",
                _checksum(scripts),
                datetime.now(UTC).isoformat(),
                SERVER_VERSION,
                int((time.monotonic() - started) * 1000),
            ),
        )
        _integrity(conn)
        _verify_preservation(conn, before)
        _version(conn, scripts)
        _finish_report_step(step, conn)
    if step is not None:
        step["outcome"] = "COMMIT"
    return True


def plan(path: Path, *, root: Path = RESOURCE_ROOT) -> list[int]:
    version = inspect(path, root=root)
    return list(range(version + 1, BASELINE_VERSION + len(discover(root)) + 1))


def apply_pending(path: Path, backup: Path, *, root: Path = RESOURCE_ROOT,
                  report: MigrationReport | None = None) -> list[int]:
    with _report_operation(report), maintenance_lock(path):
        return _apply_pending(path, backup, root=root, report=report)


def _apply_pending(path: Path, backup: Path, *, root: Path,
                   report: MigrationReport | None) -> list[int]:
    """Apply each pending migration atomically; stop at the first failure.

    The caller must stop application writers for the entire operation.
    BASELINE remains an explicit prerequisite.
    """
    scripts = _scripts(root)
    migrations = discover(root)
    applied = []
    with _connect(path, writable=True) as conn:
        with conn:
            conn.execute("BEGIN")
            version = _version(conn, scripts, migrations)
            _integrity(conn)
            _validate_sequences(conn)
            if version >= 9:
                _validate_gap_progress(conn)
                _validate_fault_chronology(conn)
                _validate_stock_schema(conn)
        if version == 0:
            raise MigrationError("Register BASELINE before applying migrations")
        for migration in migrations[version - BASELINE_VERSION:]:
            committed_step: list[dict] = []

            def mark_committed(steps=committed_step):
                if steps:
                    steps[0]["outcome"] = "COMMIT"

            with _migration_transaction(conn, rebuild=migration.rebuild, on_commit=mark_committed):
                if _version(conn, scripts, migrations) != migration.version - 1:
                    raise MigrationError("Schema changed during migration sequence")
                _integrity(conn)
                step = _begin_report_step(report, conn, migration.version - 1, migration.version)
                if step is not None:
                    committed_step.append(step)
                if not applied:
                    _backup(path, backup, scripts, migrations, version)
                    if report is not None:
                        report.backup_verified = True
                _apply_one(conn, migration, scripts, migrations)
                _finish_report_step(step, conn)
            applied.append(migration.version)
    return applied


def _apply_one(conn: sqlite3.Connection, migration: Migration,
               scripts: list[bytes], migrations: list[Migration]):
    started = time.monotonic()
    before = capture(conn)
    ledger_before = _ledger(conn)
    sequences_before = _sequences(conn)
    if migration.version == 9 and migration.name == "stock_corrections":
        _validate_inventory_quantities(conn)
    _execute_script(conn, migration.sql)
    _integrity(conn)
    if migration.version >= 6 and migration.name == "sequence_integrity":
        _validate_gap_progress(conn)
    if migration.version == 7 and migration.name == "event_time":
        _validate_gap_progress(conn)
        _validate_time_backfill(conn)
    if migration.version == 8 and migration.name == "fault_chronology":
        _validate_gap_progress(conn)
        _validate_fault_chronology(conn)
    if migration.version == 9 and migration.name == "stock_corrections":
        _validate_gap_progress(conn)
        _validate_fault_chronology(conn)
        _validate_stock_backfill(conn)
    if migration.version == 10 and migration.name == "stock_corrections_hardening":
        _validate_gap_progress(conn)
        _validate_fault_chronology(conn)
        _validate_stock_schema(conn)
    _verify_preservation(conn, before)
    if _ledger(conn) != ledger_before:
        raise MigrationError("Migration ledger changed")
    _verify_sequences(conn, sequences_before)
    conn.execute(
        "INSERT INTO schema_migrations VALUES (?, ?, ?, ?, ?, ?)",
        (migration.version, migration.name, migration.checksum,
         datetime.now(UTC).isoformat(), SERVER_VERSION,
         int((time.monotonic() - started) * 1000)),
    )
    if _version(conn, scripts, migrations) != migration.version:
        raise MigrationError("Unexpected schema version after migration")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("status", "plan", "check", "apply"))
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--backup", type=Path)
    parser.add_argument("--report-format", choices=("text", "json"))
    args = parser.parse_args()
    report = None
    try:
        if args.operation == "apply":
            if args.backup is None:
                parser.error("apply requires --backup; stop application writers first")
            if args.report_format:
                report = MigrationReport(SERVER_VERSION, str(args.db), str(args.backup))
            if inspect(args.db) == 0:
                apply_baseline(args.db, args.backup, report=report)
                if report is None:
                    print("Baseline registered; run apply again for pending migrations")
            else:
                applied = apply_pending(args.db, args.backup, report=report)
                if report is None:
                    print(f"Applied migrations: {applied}")
        else:
            version = inspect(args.db)
            print(f"Operational schema: {version}")
            if args.operation == "plan":
                print(f"Pending versions: {plan(args.db)}")
    except (MigrationError, MaintenanceBusyError, OSError, sqlite3.Error, KeyboardInterrupt) as error:
        if report is not None and report.outcome == "IN_PROGRESS":
            report.outcome = "FAILED"
            report.error = f"{type(error).__name__}: {error}"
        parser.exit(1, f"Migration refused: {error}\n")
    finally:
        if report is not None:
            print(report.render(args.report_format or "text"))


if __name__ == "__main__":
    main()
