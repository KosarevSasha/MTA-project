"""Explicit operational schema baseline; no automatic migration or DB creation."""

import argparse
import hashlib
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

BASELINE_VERSION = 1
SERVER_VERSION = "v1.6-DIAG"
ROOT = Path(__file__).resolve().parents[3]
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


def _version(conn: sqlite3.Connection, scripts: list[bytes]) -> int:
    registered = conn.execute(
        "SELECT 1 FROM sqlite_schema WHERE name = 'schema_migrations'"
    ).fetchone() is not None
    if _schema(conn) != _expected(scripts, registered=registered):
        raise MigrationError("Unrecognized operational schema; manual review required")
    if not registered:
        return 0
    rows = conn.execute(
        "SELECT version, name, checksum FROM schema_migrations ORDER BY version"
    ).fetchall()
    if rows != [(BASELINE_VERSION, "baseline", _checksum(scripts))]:
        raise MigrationError("Unsupported migration history or checksum mismatch")
    return BASELINE_VERSION


def inspect(path: Path, *, root: Path = ROOT) -> int:
    """Read-only baseline/schema and integrity validation."""
    scripts = _scripts(root)
    with _connect(path) as conn:
        conn.execute("BEGIN")
        version = _version(conn, scripts)
        _integrity(conn)
        return version


def _backup(source: Path, destination: Path, scripts: list[bytes]):
    if source.resolve() == destination.resolve():
        raise MigrationError("Backup must be a different file")
    # Exclusive creation: never overwrite an existing backup.
    with destination.open("xb"):
        pass
    try:
        with _connect(source) as src, closing(sqlite3.connect(destination)) as dst:
            src.backup(dst)
            _integrity(dst)
            if _version(dst, scripts) != 0:
                raise MigrationError("Backup is not an unversioned baseline")
    except BaseException:
        destination.unlink(missing_ok=True)
        raise


def apply_baseline(path: Path, backup: Path, *, root: Path = ROOT) -> bool:
    """Register version 1 only; caller must stop application writers first."""
    scripts = _scripts(root)
    started = time.monotonic()
    with _connect(path, writable=True) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        version = _version(conn, scripts)
        _integrity(conn)
        if version == BASELINE_VERSION:
            return False
        # The reserved write lock prevents another writer changing the source
        # between validation, backup and registration. Backup uses a reader.
        _backup(path, backup, scripts)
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
        _version(conn, scripts)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("status", "plan", "check", "apply"))
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--backup", type=Path)
    args = parser.parse_args()
    try:
        if args.operation == "apply":
            if args.backup is None:
                parser.error("apply requires --backup; stop application writers first")
            changed = apply_baseline(args.db, args.backup)
            print("Baseline registered" if changed else "Already registered")
        else:
            version = inspect(args.db)
            print(f"Operational schema: {version}")
            if args.operation == "plan":
                print("001 baseline" if version == 0 else "No pending baseline")
    except (MigrationError, OSError, sqlite3.Error) as error:
        parser.exit(1, f"Migration refused: {error}\n")


if __name__ == "__main__":
    main()
